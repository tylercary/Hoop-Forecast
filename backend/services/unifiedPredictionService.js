import dotenv from 'dotenv';
import { storePrediction, getPlayerBias, getGlobalBias } from './predictionTrackingService.js';
import fs from 'fs';
import path from 'path';
import { fileURLToPath } from 'url';

// Per-prop calibration (anchor weight, probability shrink), fitted from
// evaluated history by scripts/calibrateProps.mjs
const CALIBRATION_FILE = path.join(path.dirname(fileURLToPath(import.meta.url)), '../ml/calibration.json');
const DEFAULT_CALIBRATION = { anchor_weight: 0.15, prob_shrink: 1.0 };
let _calibration = null;
function getCalibration(propType) {
  if (!_calibration) {
    try {
      _calibration = JSON.parse(fs.readFileSync(CALIBRATION_FILE, 'utf8'));
    } catch (error) {
      console.warn('[Calibration] Using defaults:', error.message);
      _calibration = {};
    }
  }
  const entry = _calibration[propType] || _calibration._default || {};
  return {
    anchor_weight: Number.isFinite(entry.anchor_weight) ? entry.anchor_weight : DEFAULT_CALIBRATION.anchor_weight,
    prob_shrink: Number.isFinite(entry.prob_shrink) ? entry.prob_shrink : DEFAULT_CALIBRATION.prob_shrink
  };
}
export function getPropCalibration(propType) { return getCalibration(propType); }
import { predictProps as mlPredictProps } from '../ml/mlPredictionService.js';
import { buildMatchupFeatures, getMatchupEdge, resolveOpponentAbbrev } from './opponentMatchupService.js';
import { opponentContext, ensureTeamGameStatsFresh } from './teamContextService.js';
import { distinctLines, scoreBookEdges } from './bestBetService.js';
import { pickFor, pickForPrice, PICK_EDGE_MIN, EARLY_SEASON_MIN_GAMES } from '../config/pickThresholds.js';
import { buildAnchoredRow } from '../ml/anchoredRow.js';
import { loadAnchoredModel, scoreAnchored } from '../ml/anchoredModel.js';
import { MODEL_VERSION } from '../config/modelVersion.js';
import { buildPickFactors } from './pickFactorsService.js';
import { overProbabilityFromMap } from '../ml/probabilityMap.js';

dotenv.config();

/**
 * Prop type mapping to standardized format
 */
const PROP_TYPE_MAP = {
  'points': 'PTS',
  'rebounds': 'REB',
  'assists': 'AST',
  'steals': 'STL',
  'blocks': 'BLK',
  'threes': '3PM',
  'threes_made': '3PM',
  'turnovers': 'TO',
  'points_rebounds': 'PR',  // Points + Rebounds
  'points_assists': 'PA',   // Points + Assists
  'rebounds_assists': 'RA', // Rebounds + Assists
  'points_rebounds_assists': 'PRA' // Points + Rebounds + Assists
};

/**
 * Get the stat value for a specific prop type from a game
 */
export function getPropValue(game, propType) {
  switch (propType) {
    case 'points':
      return typeof game.points === 'number' ? game.points : parseFloat(game.points) || 0;
    case 'assists':
      return typeof game.assists === 'number' ? game.assists : parseFloat(game.assists) || 0;
    case 'rebounds':
      return typeof game.rebounds === 'number' ? game.rebounds : parseFloat(game.rebounds) || 0;
    case 'steals':
      return typeof game.steals === 'number' ? game.steals : parseFloat(game.steals) || 0;
    case 'blocks':
      return typeof game.blocks === 'number' ? game.blocks : parseFloat(game.blocks) || 0;
    case 'threes':
    case 'threes_made':
      return typeof game.threes === 'number' ? game.threes : 
             typeof game.threes_made === 'number' ? game.threes_made :
             parseFloat(game.threes || game.threes_made) || 0;
    case 'turnovers':
      return typeof game.turnovers === 'number' ? game.turnovers : parseFloat(game.turnovers) || 0;
    case 'pr':
    case 'points_rebounds':
      const pts1 = typeof game.points === 'number' ? game.points : parseFloat(game.points) || 0;
      const reb1 = typeof game.rebounds === 'number' ? game.rebounds : parseFloat(game.rebounds) || 0;
      return pts1 + reb1;
    case 'pa':
    case 'points_assists':
      const pts2 = typeof game.points === 'number' ? game.points : parseFloat(game.points) || 0;
      const ast1 = typeof game.assists === 'number' ? game.assists : parseFloat(game.assists) || 0;
      return pts2 + ast1;
    case 'ra':
    case 'rebounds_assists':
      const reb2 = typeof game.rebounds === 'number' ? game.rebounds : parseFloat(game.rebounds) || 0;
      const ast2 = typeof game.assists === 'number' ? game.assists : parseFloat(game.assists) || 0;
      return reb2 + ast2;
    case 'pra':
    case 'points_rebounds_assists':
      const pts3 = typeof game.points === 'number' ? game.points : parseFloat(game.points) || 0;
      const reb3 = typeof game.rebounds === 'number' ? game.rebounds : parseFloat(game.rebounds) || 0;
      const ast3 = typeof game.assists === 'number' ? game.assists : parseFloat(game.assists) || 0;
      return pts3 + reb3 + ast3;
    default:
      return 0;
  }
}

/**
 * Parse minutes from various formats
 */
function parseMinutes(mins) {
  if (!mins || mins === '0' || mins === 0) return null;
  if (typeof mins === 'number') return mins;
  if (typeof mins === 'string') {
    if (mins.includes(':')) {
      const parts = mins.split(':');
      const minutes = parseInt(parts[0]) || 0;
      const seconds = parseInt(parts[1]) || 0;
      return minutes + (seconds / 60);
    }
    const parsed = parseFloat(mins);
    return isNaN(parsed) ? null : parsed;
  }
  return null;
}

/**
 * Get player injury status from injury data
 */
function getPlayerInjuryStatus(injuryData, playerName) {
  if (!injuryData || !injuryData.playerTeamInjuries) {
    return { status: 'active', description: '', minutesReduction: 0 };
  }

  const playerInjury = injuryData.playerTeamInjuries.find(
    inj => inj.playerName && playerName && 
    inj.playerName.toLowerCase().includes(playerName.toLowerCase().split(' ').pop())
  );

  if (!playerInjury) {
    return { status: 'active', description: '', minutesReduction: 0 };
  }

  const statusLower = (playerInjury.status || '').toLowerCase();
  const description = (playerInjury.description || playerInjury.comment || '').toLowerCase();

  let status = 'active';
  let minutesReduction = 0;

  if (statusLower.includes('out') || statusLower.includes('doubtful')) {
    status = 'out';
    minutesReduction = 100;
  } else if (statusLower.includes('questionable')) {
    if (description.includes('expected to play') || description.includes('probable') || description.includes('likely to play')) {
      status = 'questionable';
      minutesReduction = 5;
    } else {
      status = 'questionable';
      minutesReduction = 10;
    }
  } else if (statusLower.includes('limited') || description.includes('minute restriction') || description.includes('limited minutes')) {
    status = 'limited';
    const minutesMatch = description.match(/(\d+)\s*min/i);
    if (minutesMatch) {
      const restrictedMins = parseInt(minutesMatch[1]);
      minutesReduction = Math.max(10, Math.min(20, 100 - (restrictedMins / 35) * 100));
    } else {
      minutesReduction = 15;
    }
  } else {
    status = 'active';
    minutesReduction = 0;
  }

  return { status, description: playerInjury.description || playerInjury.comment || '', minutesReduction };
}

/**
 * Format opponent injuries as comma-separated list with statuses
 * Also detects missing key defenders and adds contextual notes
 */
function formatOpponentInjuries(opponentInjuries, propType) {
  if (!opponentInjuries || opponentInjuries.length === 0) {
    return 'none';
  }

  // Format as "Player Name (status), Player Name (status)"
  const injuryList = opponentInjuries.map(inj => {
    const name = inj.playerName || 'Unknown';
    const status = (inj.status || 'out').toLowerCase();
    // Normalize status for display
    let displayStatus = 'out';
    if (status.includes('questionable')) {
      displayStatus = 'questionable';
    } else if (status.includes('doubtful')) {
      displayStatus = 'doubtful';
    } else if (status.includes('active') || status.includes('probable')) {
      displayStatus = 'active';
    }
    return `${name} (${displayStatus})`;
  });

  // Detect missing key defenders (prop-specific)
  const contextualNotes = [];
  const highImpactInjuries = opponentInjuries.filter(inj => (inj.impactScore || 0) >= 70);
  
  // For REBOUNDS: Check for missing rim protector/bigs
  if (propType === 'rebounds' || propType === 'points_rebounds' || propType === 'rebounds_assists' || propType === 'points_rebounds_assists') {
    const missingRimProtector = opponentInjuries.some(inj => {
      const pos = (inj.position || '').toUpperCase();
      return (pos === 'C' || pos.includes('CENTER') || pos === 'PF') && (inj.impactScore || 0) >= 70;
    });
    if (missingRimProtector) {
      contextualNotes.push('missing rim protector');
    }
  }

  // For ASSISTS: Check for missing PG defenders
  if (propType === 'assists' || propType === 'points_assists' || propType === 'rebounds_assists' || propType === 'points_rebounds_assists') {
    const hasStartingPG = opponentInjuries.some(inj => {
      const pos = (inj.position || '').toUpperCase();
      return pos === 'PG' && (inj.impactScore || 0) >= 70;
    });
    if (hasStartingPG) {
      contextualNotes.push('missing starting PG');
    }
  }

  // For POINTS/3PM: Check for missing perimeter defenders
  if (propType === 'points' || propType === 'threes' || propType === 'threes_made' || propType === 'points_assists' || propType === 'points_rebounds' || propType === 'points_rebounds_assists') {
    const hasTopPerimeterDefender = opponentInjuries.some(inj => {
      const pos = (inj.position || '').toUpperCase();
      return (pos === 'SG' || pos === 'SF' || pos.includes('GUARD') || pos.includes('FORWARD')) && 
             (inj.impactScore || 0) >= 80;
    });
    if (hasTopPerimeterDefender) {
      contextualNotes.push('missing top perimeter defender');
    }
  }

  // Check for multiple starters (high impact players)
  if (highImpactInjuries.length >= 2) {
    contextualNotes.push('missing two starters');
  }

  // Check for blowout risk (3+ high impact players out)
  if (highImpactInjuries.length >= 3) {
    contextualNotes.push('possible blowout risk');
  }

  // Combine injury list with contextual notes
  let result = injuryList.join(', ');
  if (contextualNotes.length > 0) {
    result += `; ${contextualNotes.join(', ')}`;
  }

  return result;
}

/**
 * Calculate standard deviation
 */
function calculateStdDev(values) {
  if (values.length === 0) return 0;
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  const variance = values.reduce((sum, val) => sum + Math.pow(val - mean, 2), 0) / values.length;
  return Math.sqrt(variance);
}

/**
 * Generate natural language analysis for any prop prediction
 * @param {number} predictedValue - The predicted value
 * @param {number|null} vegasLine - The Vegas betting line
 * @param {object} stats - Stats object with overall_avg, recent_3_avg, recent_5_avg, volatility, std_dev
 * @param {string} propType - The prop type (e.g., 'points', 'rebounds', 'assists')
 * @returns {string} Natural language analysis
 */
function generateAnalysis(predictedValue, vegasLine, stats, propType, coverProbability = null, extras = {}) {
  const { overall_avg, recent_3_avg, recent_5_avg, volatility, std_dev } = stats;
  const { matchupImpact, opponent, recommendation, confidence, injuryContext } = extras;
  
  // Get prop display name for combined stats
  const isCombinedProp = propType === 'points_rebounds' || propType === 'points_assists' || 
                         propType === 'rebounds_assists' || propType === 'points_rebounds_assists';
  
  const combinedPropNames = {
    'points_rebounds': 'points and rebounds',
    'points_assists': 'points and assists',
    'rebounds_assists': 'rebounds and assists',
    'points_rebounds_assists': 'points, rebounds, and assists'
  };
  
  // For combined props, use "combined stat" terminology
  const propNameSingular = isCombinedProp ? 'combined stat' : 
                           propType === 'points' ? 'point' : 
                           propType === 'rebounds' ? 'rebound' :
                           propType === 'assists' ? 'assist' :
                           propType === 'steals' ? 'steal' :
                           propType === 'blocks' ? 'block' :
                           propType === 'threes' || propType === 'threes_made' ? 'three-pointer' :
                           propType === 'turnovers' ? 'turnover' :
                           propType;
  
  const propNamePlural = isCombinedProp ? 'combined stats' :
                         propType === 'points' ? 'points' :
                         propType === 'rebounds' ? 'rebounds' :
                         propType === 'assists' ? 'assists' :
                         propType === 'steals' ? 'steals' :
                         propType === 'blocks' ? 'blocks' :
                         propType === 'threes' || propType === 'threes_made' ? 'three-pointers' :
                         propType === 'turnovers' ? 'turnovers' :
                         propType;
  
  // Build analysis sentences
  const sentences = [];
  
  // Opening sentence with prediction
  if (isCombinedProp) {
    sentences.push(`The model projects ${predictedValue.toFixed(1)} ${combinedPropNames[propType]} for the upcoming game.`);
  } else {
    sentences.push(`The model projects ${predictedValue.toFixed(1)} ${propNamePlural} for the upcoming game.`);
  }
  
  // Analyze trend: recent_3_avg vs season_avg (overall_avg)
  // This is the primary trend analysis based on user requirements
  if (recent_3_avg !== null && recent_3_avg !== undefined && overall_avg !== null && overall_avg !== undefined && overall_avg > 0) {
    const percentDiff = ((recent_3_avg - overall_avg) / overall_avg) * 100;
    
    // Rule 1: recent_3_avg > season_avg by +5% or more
    if (percentDiff >= 5) {
      // Describe as upswing, positive momentum, or above-trend scoring
      const trendPhrases = [
        { phrase: 'upswing', article: 'an' },
        { phrase: 'positive momentum', article: 'a' },
        { phrase: 'above-trend scoring', article: 'an' }
      ];
      const trend = trendPhrases[Math.floor(Math.random() * trendPhrases.length)];
      
      if (isCombinedProp) {
        sentences.push(`Recent performance shows ${trend.article} ${trend.phrase}, with ${recent_3_avg.toFixed(1)} ${combinedPropNames[propType]} in the last 3 games compared to the season average of ${overall_avg.toFixed(1)}.`);
      } else {
        sentences.push(`Recent performance shows ${trend.article} ${trend.phrase}, with ${recent_3_avg.toFixed(1)} ${propNamePlural} in the last 3 games compared to the season average of ${overall_avg.toFixed(1)}.`);
      }
      
      // Only mention regression if explicitly stating it as mild regression toward average
      // Check if prediction is below recent_3_avg, suggesting the model accounts for some regression
      if (predictedValue < recent_3_avg) {
        if (isCombinedProp) {
          sentences.push(`There may be mild regression toward the season average, which is reflected in this projection.`);
        } else {
          sentences.push(`There may be mild regression toward the season average, which is reflected in this projection.`);
        }
      }
    }
    // Rule 2: recent_3_avg is within ±5% of season_avg
    else if (percentDiff > -5 && percentDiff < 5) {
      // Describe as consistent with season norms or in line with typical performance
      const consistencyPhrases = ['consistent with season norms', 'in line with typical performance'];
      const consistencyPhrase = consistencyPhrases[Math.floor(Math.random() * consistencyPhrases.length)];
      
      if (isCombinedProp) {
        sentences.push(`Recent form (${recent_3_avg.toFixed(1)} ${combinedPropNames[propType]} in last 3 games) is ${consistencyPhrase} (season average: ${overall_avg.toFixed(1)}).`);
      } else {
        sentences.push(`Recent form (${recent_3_avg.toFixed(1)} ${propNamePlural} in last 3 games) is ${consistencyPhrase} (season average: ${overall_avg.toFixed(1)}).`);
      }
      // DO NOT mention regression for this case
    }
    // Rule 3: recent_3_avg < season_avg by -5% or more
    else {
      // Describe as slight downturn, below-trend performance, or recent dip
      const downturnPhrases = [
        { phrase: 'slight downturn', article: 'a' },
        { phrase: 'below-trend performance', article: 'a' },
        { phrase: 'recent dip', article: 'a' }
      ];
      const downturn = downturnPhrases[Math.floor(Math.random() * downturnPhrases.length)];
      
      if (isCombinedProp) {
        sentences.push(`Recent performance shows ${downturn.article} ${downturn.phrase}, with ${recent_3_avg.toFixed(1)} ${combinedPropNames[propType]} in the last 3 games compared to the season average of ${overall_avg.toFixed(1)}.`);
      } else {
        sentences.push(`Recent performance shows ${downturn.article} ${downturn.phrase}, with ${recent_3_avg.toFixed(1)} ${propNamePlural} in last 3 games compared to the season average of ${overall_avg.toFixed(1)}.`);
      }
      
      // Only mention regression if clearly stated as positive regression toward average
      // Check if prediction is above recent_3_avg, suggesting the model accounts for positive regression
      if (predictedValue > recent_3_avg) {
        if (isCombinedProp) {
          sentences.push(`The projection accounts for possible positive regression upward toward the season average.`);
        } else {
          sentences.push(`The projection accounts for possible positive regression upward toward the season average.`);
        }
      }
    }
    
    // Add recent 5-game context if available
    if (recent_5_avg !== null && recent_5_avg !== undefined) {
      if (isCombinedProp) {
        sentences.push(`Over the last 5 games, the player has averaged ${recent_5_avg.toFixed(1)} ${combinedPropNames[propType]}.`);
      } else {
        sentences.push(`Over the last 5 games, the player has averaged ${recent_5_avg.toFixed(1)} ${propNamePlural}.`);
      }
    }
  }
  // Fallback: if we don't have recent_3_avg, compare prediction to season average
  else if (overall_avg !== null && overall_avg !== undefined) {
    const avgDiff = predictedValue - overall_avg;
    if (Math.abs(avgDiff) < 0.5) {
      if (isCombinedProp) {
        sentences.push(`This aligns closely with the player's season average of ${overall_avg.toFixed(1)} ${combinedPropNames[propType]}.`);
      } else {
        sentences.push(`This aligns closely with the player's season average of ${overall_avg.toFixed(1)} ${propNamePlural}.`);
      }
    } else if (avgDiff > 0) {
      if (isCombinedProp) {
        sentences.push(`This is above the player's season average of ${overall_avg.toFixed(1)} ${combinedPropNames[propType]}.`);
      } else {
        sentences.push(`This is above the player's season average of ${overall_avg.toFixed(1)} ${propNamePlural}.`);
      }
    } else {
      if (isCombinedProp) {
        sentences.push(`This is below the player's season average of ${overall_avg.toFixed(1)} ${combinedPropNames[propType]}.`);
      } else {
        sentences.push(`This is below the player's season average of ${overall_avg.toFixed(1)} ${propNamePlural}.`);
      }
    }
  }
  
  // Reference to volatility/consistency
  if (volatility !== null && volatility !== undefined) {
    if (volatility < 20) {
      sentences.push(`The player has shown consistent performance with low volatility (${volatility.toFixed(1)}%), increasing confidence in this prediction.`);
    } else if (volatility < 40) {
      sentences.push(`Moderate volatility (${volatility.toFixed(1)}%) indicates some variability, which is considered in the projection.`);
    } else {
      sentences.push(`High volatility (${volatility.toFixed(1)}%) suggests significant game-to-game variation, making this prediction more uncertain.`);
    }
  }
  
  // Matchup context
  if (opponent && matchupImpact != null && Math.abs(matchupImpact) > 0.1) {
    if (matchupImpact > 0.3) {
      sentences.push(`The matchup against ${opponent} is favorable — their defense ranks below average in this category, boosting the projection.`);
    } else if (matchupImpact > 0.1) {
      sentences.push(`The matchup against ${opponent} provides a slight edge, as their defense is somewhat permissive in this area.`);
    } else if (matchupImpact < -0.3) {
      sentences.push(`The matchup against ${opponent} is tough — their defense is elite in this category, pulling the projection down.`);
    } else if (matchupImpact < -0.1) {
      sentences.push(`The matchup against ${opponent} is slightly unfavorable, as their defense ranks above average here.`);
    }
  } else if (opponent) {
    sentences.push(`The matchup against ${opponent} is neutral and doesn't significantly shift the projection.`);
  }

  // Injury context
  if (injuryContext) {
    sentences.push(injuryContext);
  }

  // Reference to Vegas line with cover probability and recommendation
  if (vegasLine !== null && vegasLine !== undefined) {
    if (coverProbability !== null && coverProbability !== undefined) {
      if (recommendation === 'OVER') {
        sentences.push(`The model sees ${coverProbability.toFixed(0)}% over probability on the ${vegasLine.toFixed(1)} line — recommending OVER.`);
      } else if (recommendation === 'UNDER') {
        sentences.push(`The model sees only ${coverProbability.toFixed(0)}% over probability on the ${vegasLine.toFixed(1)} line — recommending UNDER.`);
      } else {
        sentences.push(`At ${coverProbability.toFixed(0)}% over probability on the ${vegasLine.toFixed(1)} line, there's no clear edge — no strong recommendation.`);
      }
    } else {
      const lineDiff = predictedValue - vegasLine;
      if (Math.abs(lineDiff) < 0.5) {
        sentences.push(`This projection closely matches the Vegas line of ${vegasLine.toFixed(1)}.`);
      } else if (lineDiff > 0) {
        sentences.push(`The model projects above the Vegas line of ${vegasLine.toFixed(1)}.`);
      } else {
        sentences.push(`The model projects below the Vegas line of ${vegasLine.toFixed(1)}.`);
      }
    }
  }

  return sentences.join(' ');
}

/**
 * Calculate confidence level — how confident are we in our edge over the line.
 * Larger deviation from Vegas + low volatility = higher confidence.
 */
function calculateConfidenceLevel(predictedValue, vegasLine, volatility = 30) {
  if (!vegasLine) return 'Medium';

  const diff = Math.abs(predictedValue - vegasLine);
  const diffPercent = (diff / vegasLine) * 100;

  // No meaningful edge over Vegas
  if (diffPercent < 3) return 'Low';

  // Factor in volatility: low vol = more trustworthy edge
  if (volatility < 25) {
    return diffPercent >= 8 ? 'High' : 'Medium';
  } else if (volatility < 45) {
    return diffPercent >= 12 ? 'High' : 'Medium';
  } else {
    // High volatility — only high confidence with very large edge
    return diffPercent >= 18 ? 'High' : diffPercent >= 10 ? 'Medium' : 'Low';
  }
}

/**
 * Spread used for every probability on the page: the player's game-to-game
 * standard deviation for this prop, with a floor so thin logs or very steady
 * players don't produce absurd certainty.
 */
function predictionSigma(stdDev, seasonAvg) {
  const floor = Math.max(0.5, seasonAvg * 0.12);
  return Math.max(stdDev || 0, floor);
}

/**
 * Error function approximation for normal distribution
 */
function erf(x) {
  const a1 =  0.254829592;
  const a2 = -0.284496736;
  const a3 =  1.421413741;
  const a4 = -1.453152027;
  const a5 =  1.061405429;
  const p  =  0.3275911;

  const sign = x < 0 ? -1 : 1;
  x = Math.abs(x);

  const t = 1.0 / (1.0 + p * x);
  const y = 1.0 - (((((a5 * t + a4) * t) + a3) * t + a2) * t + a1) * t * Math.exp(-x * x);

  return sign * y;
}

/**
 * Calculate cover probability using normal distribution
 */
function calculateCoverProbability(prediction, line, stdDev) {
  if (!prediction || !line) return null;

  // Use stdDev as error margin, or estimate if not available
  const errorMargin = stdDev || Math.max(2, Math.abs(prediction - line) * 0.3);

  // Calculate z-score for OVER probability
  const zScore = (prediction - line) / errorMargin;

  // P(X > line) using cumulative distribution function
  const probability = 0.5 * (1 + erf(zScore / Math.sqrt(2)));

  return Math.max(0, Math.min(1, probability)) * 100; // Return as percentage
}

/**
 * Calculate recommendation based on cover probability (not just mean prediction)
 * This accounts for volatility and actual hit probability
 */
function calculateRecommendation(predictedValue, vegasLine, stdDev = null) {
  if (!vegasLine) return null;

  // Calculate cover probability accounting for volatility
  const coverProbability = calculateCoverProbability(predictedValue, vegasLine, stdDev);

  if (!coverProbability) return null;

  // Recommend OVER if cover probability > 55% (accounting for vig)
  if (coverProbability > 55) return 'OVER';

  // Recommend UNDER if cover probability < 45% (accounting for vig)
  if (coverProbability < 45) return 'UNDER';

  // No strong recommendation if probability is between 45-55%
  return null;
}

/**
 * Build prop-specific features from game history for prediction pipeline
 */
function buildPropFeatures(games, playerName, propType, nextGameInfo, injuryData, bettingLine, matchupFeatures = null) {
  const chronologicalGames = [...games].reverse();
  const valuesArray = chronologicalGames.map(g => getPropValue(g, propType));

  const avgValue = valuesArray.reduce((a, b) => a + b, 0) / valuesArray.length;
  const stdDev = calculateStdDev(valuesArray);
  const volatility = avgValue > 0 ? (stdDev / avgValue) * 100 : 0;

  const recent3Count = Math.min(3, valuesArray.length);
  const recent5Count = Math.min(5, valuesArray.length);
  const recent3Avg = valuesArray.slice(-recent3Count).reduce((a, b) => a + b, 0) / recent3Count;
  const recent5Avg = valuesArray.slice(-recent5Count).reduce((a, b) => a + b, 0) / recent5Count;

  // Injury status
  const playerInjury = getPlayerInjuryStatus(injuryData, playerName);

  // Format opponent injuries
  const oppInjuries = injuryData?.opponentInjuries || [];
  const oppInjuriesFormatted = formatOpponentInjuries(oppInjuries, propType);

  return {
    playerName,
    propType,
    vegasLine: bettingLine || null,
    recentAvg3: Math.round(recent3Avg * 10) / 10,
    recentAvg5: Math.round(recent5Avg * 10) / 10,
    seasonAvg: Math.round(avgValue * 10) / 10,
    injuryStatus: playerInjury.status,
    oppInjuries: oppInjuriesFormatted,
    gamesCount: games.length,
    volatility: Math.round(volatility * 10) / 10,
    stdDev: Math.round(stdDev * 10) / 10,
    nextGameInfo,
    matchupFeatures: matchupFeatures || null
  };
}

/**
 * Calculate over/under confidence using matchup-enhanced analysis.
 * Combines statistical cover probability with matchup edge for a refined confidence score.
 *
 * @param {number} prediction - Predicted stat value
 * @param {number} line - Betting line
 * @param {number} stdDev - Standard deviation of player's recent stats
 * @param {number} matchupEdge - Matchup edge score from opponent analysis (-1 to 1)
 * @param {number} volatility - Player volatility percentage
 * @returns {Object} { overProbability, confidence, recommendation, edgeStrength }
 */
function calculateEnhancedOverUnder(prediction, line, stdDev, matchupEdge = 0, volatility = 30, probShrink = 1.0) {
  if (!prediction || !line) {
    return { overProbability: 50, confidence: 'Low', recommendation: null, edgeStrength: 0 };
  }

  // Base cover probability from statistical model
  const baseCoverProb = calculateCoverProbability(prediction, line, stdDev) || 50;

  // Matchup adjustment: shift probability based on opponent context
  // matchupEdge ranges roughly -0.3 to +0.3; scale to probability points
  const matchupShift = matchupEdge * 8; // ±2.4 percentage points typical

  // Combine, then pull toward 50/50 by the calibrated shrink: the raw normal
  // curve has historically been overconfident for these props
  const rawProb = Math.max(5, Math.min(95, baseCoverProb + matchupShift));
  const adjustedProb = 50 + (rawProb - 50) * probShrink;

  // Edge strength: how far from 50/50 is this pick? (0-50 scale)
  const edgeStrength = Math.abs(adjustedProb - 50);

  // Confidence tiers: edge strength indicates how far from 50/50 the pick is.
  // With Vegas-anchored predictions, edges are smaller and more meaningful.
  // Low volatility + decent edge = high confidence.
  let confidence;
  if (edgeStrength >= 12 && volatility < 30) {
    confidence = 'High';
  } else if (edgeStrength >= 6 && volatility < 45) {
    confidence = 'Medium';
  } else {
    confidence = 'Low';
  }

  // Recommendation: only recommend when there's meaningful edge
  // Since the model now anchors to Vegas, the edge is small — only recommend
  // when probability is decisively directional (60/40)
  let recommendation = null;
  if (adjustedProb > 60) recommendation = 'OVER';
  else if (adjustedProb < 40) recommendation = 'UNDER';

  return {
    overProbability: Math.round(adjustedProb * 10) / 10,
    confidence,
    recommendation,
    edgeStrength: Math.round(edgeStrength * 10) / 10,
    matchupImpact: Math.round(matchupShift * 10) / 10,
  };
}

/**
 * The game date as YYYY-MM-DD. Callers pass either an ISO commence_time, an
 * ISO date, or the display form ("Oct 20, 2026"); the tip-off time wins.
 */
function isoGameDate(nextGameInfo) {
  const raw = nextGameInfo?.commence_time || nextGameInfo?.date;
  if (!raw) return new Date().toISOString().slice(0, 10);
  if (/^\d{4}-\d{2}-\d{2}/.test(String(raw))) return String(raw).slice(0, 10);
  const parsed = new Date(raw);
  return isNaN(parsed.getTime()) ? new Date().toISOString().slice(0, 10) : parsed.toISOString().slice(0, 10);
}

/**
 * Predict several props for one player with a single model call.
 *
 * @param {Array} games        game log, most recent first
 * @param {string} playerName
 * @param {Object} lines       { propType: vegasLine } for every prop to predict
 * @param {Object} nextGameInfo { date, opponent, isHome, team, commence_time? }
 * @param {Object} injuryData
 * @param {Object} [options]   { markets: { propType: marketFeatureService summary }, gameSpread: oddsService.getGameSpread result,
 *                               books: { propType: odds prop with all_bookmakers } }
 *   When books are given, the edge model is also scored at every line those
 *   books post, and each result carries best_bet / book_edges (bestBetService).
 * @returns {Promise<Object>}  { propType: predictionResult }
 */
export async function predictPropsFromGames(games, playerName, lines, nextGameInfo = null, injuryData = null, options = {}) {
  if (!games || games.length < 3) {
    throw new Error(`Insufficient game data for prediction. Need at least 3 games, got ${games?.length || 0}.`);
  }
  const propTypes = Object.keys(lines);
  if (propTypes.length === 0) return {};

  // Opponent context is shared by every prop. The caller's resolved opponent
  // wins; otherwise work it out from the event's team names.
  let opponentAbbrev = nextGameInfo?.opponent || null;
  if (!opponentAbbrev && nextGameInfo) {
    try {
      const lastGame = games[0];
      opponentAbbrev = resolveOpponentAbbrev(nextGameInfo, nextGameInfo.team || lastGame?.team || lastGame?.teamAbbrev || null);
    } catch (err) {
      console.warn('[Matchup] Could not resolve opponent:', err.message);
    }
  }

  // Context the line does not state, for the edge model (null = unknown).
  // Opponent allowances come from the team box-score file as of the game
  // date, so training can rebuild the same numbers from the stored record.
  const gameDate = isoGameDate(nextGameInfo);
  ensureTeamGameStatsFresh(); // background; this call reads whatever is on file
  const opponentCtx = opponentAbbrev ? opponentContext(opponentAbbrev, gameDate) : null;
  const lastName = playerName.toLowerCase().split(' ').pop();
  const teamOut = injuryData?.playerTeamInjuries
    ? injuryData.playerTeamInjuries.filter(inj => inj.structuredStatus === 'out' && !inj.playerName?.toLowerCase().includes(lastName))
    : null;
  const oppOut = injuryData?.opponentInjuries ? injuryData.opponentInjuries.filter(inj => inj.structuredStatus === 'out') : null;
  const teammatesOutKey = teamOut ? teamOut.filter(inj => inj.impactScore >= 80).length : null;
  // Impact-weighted absences: sum over players out of (impact - 50) / 10, so
  // a 90-impact star counts 4 and a 55 bench player 0.5. Recorded on every
  // prediction (edge_context) so a retrain can learn what the line already
  // prices in; the shipped model does not use the risk family yet.
  const impactSum = (list) => (list ? Math.round(list.reduce((s, inj) => s + Math.max(0, ((inj.impactScore ?? 50) - 50)) / 10, 0) * 100) / 100 : null);
  const risk = {
    game_spread_abs: options.gameSpread?.abs ?? null,
    teammates_out_key: teammatesOutKey,
    teammates_out_impact: impactSum(teamOut),
    opp_out_impact: impactSum(oppOut)
  };
  const edgeContextRecord = {
    opponent: opponentAbbrev, game_date: gameDate, is_home: nextGameInfo?.isHome ?? null,
    ...(opponentCtx || {}), ...risk
  };

  // One feature build, one Python process for all requested props. The model
  // is told about the UPCOMING game (home/away, rest) rather than the last one.
  const modelContext = {
    isHome: nextGameInfo?.isHome ?? null,
    nextGameDate: nextGameInfo?.commence_time || nextGameInfo?.date || null
  };
  const formatted = propTypes.map(p => PROP_TYPE_MAP[p] || p.toUpperCase());
  // Every line the books post for a prop is scored in the same process as
  // the consensus line, so the best bet across books costs no extra spawn
  const altLines = {};
  for (const propType of propTypes) {
    const books = options.books?.[propType];
    if (books) altLines[propType] = distinctLines({ ...books, line: lines[propType] });
  }
  // Context for the market-anchored pick model's rows (ml/anchoredRow.js)
  const anchoredContext = {
    playerName, night: gameDate, team: nextGameInfo?.team || null,
    commenceTime: nextGameInfo?.commence_time || null, games, edgeContext: edgeContextRecord,
    first: options.firstByProp || null, createdAt: null
  };
  const { predictions: rawPredictions, errors: modelErrors, features: mlFeatureVector, edge: edgeByProp = {}, anchored: anchoredByProp = {} } =
    await mlPredictProps(games, formatted, modelContext, lines, { markets: options.markets || {}, opponent: opponentCtx, risk, altLines, anchored: anchoredContext });

  const results = {};
  for (const propType of propTypes) {
    const propTypeFormatted = PROP_TYPE_MAP[propType] || propType.toUpperCase();
    const rawPrediction = rawPredictions[propTypeFormatted];
    if (rawPrediction == null) {
      console.error(`[PIPELINE-${propTypeFormatted}] Model error:`, modelErrors?.[propTypeFormatted]);
      continue;
    }
    try {
      let matchupFeatures = null;
      let matchupEdge = 0;
      if (opponentAbbrev) {
        try {
          matchupFeatures = await buildMatchupFeatures(opponentAbbrev, propType);
          matchupEdge = getMatchupEdge(matchupFeatures, propType);
        } catch (matchupErr) {
          console.warn('[Matchup] Failed to build matchup features:', matchupErr.message);
        }
      }
      const features = buildPropFeatures(games, playerName, propType, nextGameInfo, injuryData, lines[propType], matchupFeatures);
      results[propType] = finalizePrediction({
        rawPrediction, features, propType, playerName, games, nextGameInfo, injuryData,
        matchupEdge, opponentAbbrev, mlFeatureVector, edge: edgeByProp[propType] || null,
        market: options.markets?.[propType] || null, edgeContext: edgeContextRecord,
        books: options.books?.[propType] || null, anchored: anchoredByProp[propType] || null
      });
    } catch (error) {
      console.error(`[PIPELINE-${propTypeFormatted}] Prediction failed:`, error);
    }
  }
  return results;
}

/**
 * Predict one prop (kept for single-prop callers; uses the batch path).
 */
export async function predictPropFromGames(games, playerName, propType = 'points', nextGameInfo = null, injuryData = null, bettingLine = null, options = {}) {
  const results = await predictPropsFromGames(games, playerName, { [propType]: bettingLine }, nextGameInfo, injuryData, options);
  if (!results[propType]) {
    throw new Error(`Prediction failed for ${propType}`);
  }
  return results[propType];
}

/**
 * Everything after the model: injuries, recent-form blend, matchup, learned
 * bias, Vegas anchoring, probabilities, text. Identical for every prop.
 */
/**
 * Over/under verdict from an already-calibrated over probability (edge model path).
 * Picks need a real margin over the -110 break-even (52.4%).
 */
// Bumped whenever the prediction logic changes (backend/config/modelVersion.js)
// so the slate batch re-predicts stored rows made by an older version and the
// live record grades only the current one
export { MODEL_VERSION };

/** NBA season label ("2026-27") a game date belongs to. */
function seasonLabelFor(dateValue) {
  const d = new Date(dateValue);
  if (isNaN(d.getTime())) return null;
  const y = d.getFullYear();
  const startYear = d.getMonth() >= 8 ? y : y - 1; // seasons start in September/October
  return `${startYear}-${String((startYear + 1) % 100).padStart(2, '0')}`;
}

/**
 * Early-season / role-change guard.
 *
 * The model only knows the player's logged games. Two situations where that
 * is not enough, and where the market line carries information the model
 * cannot see:
 *   - no games yet this season: last season's role (and its garbage-time
 *     minutes) may be gone. Shrink the stated probability halfway to 50.
 *   - the line sits far from the player's 10-game average (below 75% or
 *     above 133%): the book is pricing a changed role (minutes restriction,
 *     new starter ahead, return from injury). Shrink again.
 * Shrinking only ever moves toward 50: it can turn a pick into a lean and
 * cap confidence at Medium, never create a pick or flip a side. Returns the
 * adjusted verdict and a caution object (null when nothing applied).
 */
export function applyEarlySeasonGuard(ouResult, { games, propType, line, gameDate, center = 50 }, verdict = edgeOverUnder) {
  if (!ouResult || !(line > 0)) return { ouResult, caution: null };
  const reasons = [];
  let factor = 1;
  const season = seasonLabelFor(gameDate || new Date());
  const seasonGames = games.filter(g => (g.season && g.season === season) || (!g.season && seasonLabelFor(g.date || g.game_date) === season)).length;
  if (seasonGames === 0) { reasons.push('no_games_this_season'); factor *= 0.5; }
  const last10 = games.slice(0, 10).map(g => getPropValue(g, propType));
  const avg10 = last10.length ? last10.reduce((s, v) => s + v, 0) / last10.length : 0;
  const ratio = avg10 > 0 ? line / avg10 : null;
  if (ratio != null && (ratio < 0.75 || ratio > 1.33)) { reasons.push(ratio < 0.75 ? 'line_far_below_average' : 'line_far_above_average'); factor *= 0.6; }
  // Too few games this season to trust a pick either way: show the lean,
  // keep grading it, but do not call it a pick
  const tooEarly = EARLY_SEASON_MIN_GAMES > 0 && seasonGames < EARLY_SEASON_MIN_GAMES;
  if (tooEarly && !reasons.includes('no_games_this_season')) reasons.push('few_games_this_season');
  if (!reasons.length) return { ouResult, caution: null };

  // Shrink toward `center`: 50 for the edge model; for the market-anchored
  // model the market's own probability, since the line already carries the
  // role information this guard stands in for, and shrinking a price-relative
  // verdict toward 50 would otherwise manufacture picks against favourites
  const rawProb = ouResult.overProbability;
  const c = Number.isFinite(Number(center)) ? Number(center) : 50;
  const prob = Math.round((c + (rawProb - c) * factor) * 10) / 10;
  const adjusted = verdict(prob);
  if (adjusted.confidence === 'High') adjusted.confidence = 'Medium';
  if (tooEarly) {
    adjusted.recommendation = null;
    adjusted.confidence = 'Low';
  }
  return {
    ouResult: adjusted,
    caution: {
      reasons,
      factor: Math.round(factor * 100) / 100,
      raw_over_probability: rawProb,
      season_games: seasonGames,
      min_games: EARLY_SEASON_MIN_GAMES,
      leans_only: tooEarly,
      line_over_avg10: ratio != null ? Math.round(ratio * 100) / 100 : null
    }
  };
}

/**
 * Over/under verdict for the market-anchored model. The probability is the
 * model's P(over); the pick is the side whose probability beats the implied
 * probability of its posted price by PICK_EDGE_MIN (config/pickThresholds.js),
 * never the side merely far from 50: a 54% under priced at -125 (55.6%) is
 * not a bet. Rows without a two-way price (pick'em sites) get no pick.
 */
export function anchoredOverUnder(overProbability, market) {
  const prob = Math.max(1, Math.min(99, overProbability));
  const pick = pickForPrice(prob, market);
  const edgeStrength = Math.abs(prob - 50);
  const confidence = pick.side ? (pick.edge >= 2 * PICK_EDGE_MIN ? 'Medium' : 'Low') : 'Low';
  return {
    overProbability: Math.round(prob * 10) / 10,
    confidence,
    recommendation: pick.side,
    edgeStrength: Math.round(edgeStrength * 10) / 10,
    matchupImpact: 0,
    // Margin over the price, in probability (0.02 = two points), for the side
    // picked or, with no pick, the better side; price is that side's implied
    // probability with vig. Stored on the record as pick_edge / pick_price.
    pick: { side: pick.side, edge: pick.edge, price: pick.price, edge_over: pick.edge_over, edge_under: pick.edge_under }
  };
}

/** Standard normal quantile (Acklam's approximation, |error| < 1.2e-9). */
function normalQuantile(p) {
  if (!(p > 0 && p < 1)) return p <= 0 ? -Infinity : Infinity;
  const a = [-3.969683028665376e+01, 2.209460984245205e+02, -2.759285104469687e+02, 1.383577518672690e+02, -3.066479806614716e+01, 2.506628277459239e+00];
  const b = [-5.447609879822406e+01, 1.615858368580409e+02, -1.556989798598866e+02, 6.680131188771972e+01, -1.328068155288572e+01];
  const c = [-7.784894002430293e-03, -3.223964580411365e-01, -2.400758277161838e+00, -2.549732539343734e+00, 4.374664141464968e+00, 2.938163982698783e+00];
  const d = [7.784695709041462e-03, 3.224671290700398e-01, 2.445134137142996e+00, 3.754408661907416e+00];
  const plow = 0.02425, phigh = 1 - plow;
  let q, r;
  if (p < plow) {
    q = Math.sqrt(-2 * Math.log(p));
    return (((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
  }
  if (p > phigh) {
    q = Math.sqrt(-2 * Math.log(1 - p));
    return -(((((c[0] * q + c[1]) * q + c[2]) * q + c[3]) * q + c[4]) * q + c[5]) / ((((d[0] * q + d[1]) * q + d[2]) * q + d[3]) * q + 1);
  }
  q = p - 0.5; r = q * q;
  return (((((a[0] * r + a[1]) * r + a[2]) * r + a[3]) * r + a[4]) * r + a[5]) * q / (((((b[0] * r + b[1]) * r + b[2]) * r + b[3]) * r + b[4]) * r + 1);
}

function edgeOverUnder(overProbability) {
  // overProbability already carries the live calibration shrink
  // (ml/probabilityMap.js), so the same number feeds the page, Best Bets and
  // the per-book scoring
  const prob = Math.max(5, Math.min(95, overProbability));
  const edgeStrength = Math.abs(prob - 50);
  // No 'High' tier: live grading showed the far-from-50 picks hit no better
  // than the rest, so distance from 50 does not earn a stronger label
  const confidence = edgeStrength >= 5 ? 'Medium' : 'Low';
  const recommendation = pickFor(prob);
  return {
    overProbability: Math.round(prob * 10) / 10,
    confidence,
    recommendation,
    edgeStrength: Math.round(edgeStrength * 10) / 10,
    matchupImpact: 0
  };
}

function finalizePrediction({ rawPrediction, features, propType, playerName, games, nextGameInfo, injuryData, matchupEdge, opponentAbbrev, mlFeatureVector, edge = null, market = null, edgeContext = null, books = null, anchored: anchoredIn = null }) {
  const statsForAnalysis = {
    overall_avg: features.seasonAvg,
    recent_3_avg: features.recentAvg3,
    recent_5_avg: features.recentAvg5,
    volatility: features.volatility,
    std_dev: features.stdDev
  };

  // OUT players: nothing to predict
  if (features.injuryStatus === 'out') {
    return {
      player: playerName,
      [`predicted_${propType}`]: 0,
      predicted_points: propType === 'points' ? 0 : null,
      analysis: 'The player is currently listed as out and will not play in the upcoming game. This prediction reflects that status.',
      confidence: 'High',
      error_margin: 0,
      recommendation: null,
      over_probability: null,
      edge_strength: 0,
      matchup_impact: 0,
      games_used: games.length,
      method: 'player_out',
      prop_type: propType,
      stats: statsForAnalysis
    };
  }

  let finalPredictedValue = rawPrediction;

  // Recent form blend, scaled by volatility
  const recentDeviation = features.recentAvg3 - rawPrediction;
  const vol = features.volatility || 0;
  if (Math.abs(recentDeviation) > 1.5 && features.recentAvg3 > 0) {
    const blendRatio = vol < 15 ? 0.15 : vol > 50 ? 0.45 : 0.15 + (vol - 15) / 35 * 0.30;
    const maxCap = Math.max(3, features.seasonAvg * 0.15);
    const rawAdjustment = recentDeviation * blendRatio;
    finalPredictedValue += Math.sign(rawAdjustment) * Math.min(Math.abs(rawAdjustment), maxCap);
  }

  // Matchup adjustment (~8% of season avg at most)
  if (matchupEdge !== 0 && features.seasonAvg > 0) {
    const matchupAdjustment = matchupEdge * features.seasonAvg * 0.08;
    finalPredictedValue += Math.sign(matchupAdjustment) * Math.min(Math.abs(matchupAdjustment), features.seasonAvg * 0.1);
  }

  // Learned bias from evaluated predictions (player first, then prop-wide)
  const playerBias = getPlayerBias(playerName, propType);
  if (playerBias !== null) {
    finalPredictedValue += Math.sign(playerBias) * Math.min(Math.abs(playerBias), 5);
  } else {
    const globalBias = getGlobalBias(propType);
    if (globalBias !== null) {
      finalPredictedValue += Math.sign(globalBias) * Math.min(Math.abs(globalBias), 4);
    }
  }

  const calibration = getCalibration(propType);
  const preAnchorValue = finalPredictedValue;
  const sigma = predictionSigma(features.stdDev, features.seasonAvg);
  const hasLine = features.vegasLine && features.vegasLine > 0;
  const useEdge = hasLine && edge && Number.isFinite(edge.residual) && edge.probabilityMap;
  let ouResult;
  let edgeResidual = null;
  // Market-anchored pick model: P(over) = f(market no-vig price, the player's
  // averages against the line, availability). Normally scored by the Python
  // bridge in the same process as the projections (ml/anchored_xgb_scoring.py)
  // and handed in as `anchored`; a pure-JS logistic spec (ml/anchoredModel.js)
  // is the alternative when ml/models/anchored_model.json is shipped instead.
  // Either replaces the edge residual as the probability source, and the pick
  // rule becomes margin over the price.
  let anchored = hasLine && anchoredIn && Number.isFinite(anchoredIn.pOver) ? { pOver: anchoredIn.pOver, version: anchoredIn.version || null, row: anchoredIn.row || null } : null;
  const anchoredSpec = !anchored && hasLine && mlFeatureVector ? loadAnchoredModel() : null;
  if (anchoredSpec) {
    try {
      const row = buildAnchoredRow({
        playerName, prop: propType, line: features.vegasLine, night: isoGameDate(nextGameInfo),
        team: nextGameInfo?.team || null, featureVector: mlFeatureVector, market, edgeContext,
        modelValue: rawPrediction, games, commenceTime: nextGameInfo?.commence_time || null
      });
      const pOver = scoreAnchored(anchoredSpec, row);
      if (pOver != null) anchored = { pOver, version: anchoredSpec.version || null, row };
    } catch (anchoredErr) {
      console.warn('[Anchored] scoring failed, falling back:', anchoredErr.message);
    }
  }
  // Best bet across books: only the edge model can be scored at other lines.
  // The consensus-line verdict above stays the tracked prediction.
  let bookEdges = null;
  if (useEdge && books) {
    const residualByLine = { ...(edge.byLine || {}), [features.vegasLine]: edge.residual };
    bookEdges = scoreBookEdges({ ...books, line: features.vegasLine }, residualByLine, edge.probabilityMap);
  }

  if (anchored) {
    ouResult = anchoredOverUnder(anchored.pOver * 100, market);
    // The projection shown is the line moved by the player's own spread to
    // the point whose normal tail equals the stated probability, so the
    // number and the verdict never disagree; capped like the edge residual.
    const cap = Math.max(1, features.vegasLine * 0.15);
    const shift = sigma * normalQuantile(Math.min(0.99, Math.max(0.01, anchored.pOver)));
    finalPredictedValue = features.vegasLine + Math.max(-cap, Math.min(cap, shift));
    if (useEdge) edgeResidual = Math.max(-cap, Math.min(cap, edge.residual)); // kept on the record for comparison only
  } else if (useEdge) {
    // Edge model: trained on evaluated history to predict actual - line, with
    // its own fitted map from residual to P(over). The projection is the line
    // plus that residual (capped), and the probability comes from the map,
    // not from a normal curve around the projection.
    const cap = Math.max(1, features.vegasLine * 0.15);
    edgeResidual = Math.max(-cap, Math.min(cap, edge.residual));
    finalPredictedValue = features.vegasLine + edgeResidual;
    // Probability from the shared map on the CAPPED residual (one formula for
    // the page, Best Bets and the per-book scoring)
    ouResult = edgeOverUnder(overProbabilityFromMap(edge.probabilityMap, edge.residual, features.vegasLine));
  } else {
    // Fallback (no line, or edge model unavailable): anchor the blended model
    // value to the line by the calibrated share of its deviation, capped at
    // 10% of the line, and read the probability off the calibrated spread
    if (hasLine) {
      const modelDeviation = finalPredictedValue - features.vegasLine;
      const maxAdj = features.vegasLine * 0.10;
      finalPredictedValue = features.vegasLine + Math.sign(modelDeviation) * Math.min(Math.abs(modelDeviation) * calibration.anchor_weight, maxAdj);
    }
    ouResult = calculateEnhancedOverUnder(finalPredictedValue, features.vegasLine, sigma, matchupEdge, features.volatility, calibration.prob_shrink);
  }

  // Season-start and role-change caution (see applyEarlySeasonGuard)
  const marketCenter = anchored && market && Number.isFinite(Number(market.over_prob_novig)) ? Number(market.over_prob_novig) * 100 : 50;
  const guarded = applyEarlySeasonGuard(ouResult, {
    games, propType, line: features.vegasLine,
    gameDate: nextGameInfo?.commence_time || nextGameInfo?.date || null,
    center: marketCenter
  }, anchored ? (p) => anchoredOverUnder(p, market) : edgeOverUnder);
  ouResult = guarded.ouResult;
  const caution = guarded.caution;

  const predictedValueRounded = Math.max(0, Math.round(finalPredictedValue * 10) / 10);

  let injuryContext = null;
  if (injuryData) {
    const lastName = playerName.toLowerCase().split(' ').pop();
    const keyInjuries = (injuryData.playerTeamInjuries || [])
      .filter(inj => inj.structuredStatus === 'out' && inj.impactScore >= 70 && !inj.playerName?.toLowerCase().includes(lastName));
    const oppKeyInjuries = (injuryData.opponentInjuries || []).filter(inj => inj.structuredStatus === 'out' && inj.impactScore >= 70);
    if (keyInjuries.length > 0) {
      const names = keyInjuries.map(i => i.playerName).join(', ');
      injuryContext = `Key teammate${keyInjuries.length > 1 ? 's' : ''} ${names} ${keyInjuries.length > 1 ? 'are' : 'is'} out, which may increase usage and opportunity.`;
    }
    if (oppKeyInjuries.length > 0) {
      const names = oppKeyInjuries.map(i => i.playerName).join(', ');
      const oppContext = `Opponent is missing ${names}, which could affect the defensive matchup.`;
      injuryContext = injuryContext ? `${injuryContext} ${oppContext}` : oppContext;
    }
  }

  const analysis = generateAnalysis(finalPredictedValue, features.vegasLine, statsForAnalysis, propType, ouResult.overProbability, {
    matchupImpact: ouResult.matchupImpact,
    opponent: opponentAbbrev,
    recommendation: ouResult.recommendation,
    confidence: ouResult.confidence,
    injuryContext
  });

  // What is influencing the verdict, for the player page (pickFactorsService)
  let factors = null;
  try {
    factors = buildPickFactors({
      propType, line: features.vegasLine, games, values: games.map(g => getPropValue(g, propType)), features,
      edgeContext, injuryData, playerName, caution, modelValue: rawPrediction,
      edgeResidual: !anchored && useEdge ? edgeResidual : null, opponent: opponentAbbrev, nextGameInfo
    });
  } catch (factorErr) {
    console.warn('[Factors] Could not build pick factors:', factorErr.message);
  }

  const predictionResult = {
    player: playerName,
    [`predicted_${propType}`]: predictedValueRounded,
    predicted_points: propType === 'points' ? predictedValueRounded : null,
    model_value: Math.round(rawPrediction * 10) / 10,
    pre_anchor_value: Math.round(preAnchorValue * 10) / 10,
    anchor_weight: useEdge ? null : calibration.anchor_weight,
    edge_residual: edgeResidual != null ? Math.round(edgeResidual * 100) / 100 : null,
    // 'market': market-anchored model; 'edge': residual model; 'anchored': the
    // line-anchored fallback when neither model could score the row
    model_variant: anchored ? 'market' : useEdge ? 'edge' : 'anchored',
    model_version: MODEL_VERSION,
    anchored_version: anchored ? anchored.version : null,
    // The market's own no-vig P(over) at the line and the pick's margin over
    // its price (probability; null without a two-way price)
    market_probability: market && market.over_prob_novig != null && Number.isFinite(Number(market.over_prob_novig)) ? Math.round(Number(market.over_prob_novig) * 1000) / 10 : null,
    pick_edge: ouResult.pick?.edge ?? null,
    pick_price: ouResult.pick?.price ?? null,
    caution,
    factors,
    analysis,
    confidence: ouResult.confidence,
    error_margin: Math.round(sigma * 10) / 10,
    recommendation: ouResult.recommendation,
    over_probability: ouResult.overProbability,
    edge_strength: ouResult.edgeStrength,
    matchup_impact: ouResult.matchupImpact,
    betting_line: features.vegasLine,
    market,
    edge_context: edgeContext,
    // Best available bet across books and the per-(book, line, side) table
    // behind it; null / [] when books were not supplied or the edge model is off
    best_bet: bookEdges?.best_bet ?? null,
    book_edges: bookEdges?.book_edges ?? null,
    games_used: games.length,
    method: 'xgboost_model',
    prop_type: propType,
    opponent: opponentAbbrev,
    stats: statsForAnalysis
  };

  if (nextGameInfo && nextGameInfo.date) {
    try {
      storePrediction(playerName, predictionResult, games, nextGameInfo, propType, mlFeatureVector);
    } catch (trackError) {
      console.warn('Failed to store prediction for tracking:', trackError.message);
    }
  }

  return predictionResult;
}
