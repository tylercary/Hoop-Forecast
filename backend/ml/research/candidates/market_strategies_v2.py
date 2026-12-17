"""Wrapper: candidate market_strategies with VARIANT='v2' (see market_strategies.py)."""
import os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import market_strategies as _base

FEATURES = _base.FEATURES


def fit(train_df):
    return _base.fit(train_df, variant='v2')


def predict(model, df):
    return _base.predict(model, df)
