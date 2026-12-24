"""The six model candidates (spec 4.3), shared by Stage 1 and Stage 2. All minimise squared error."""

from __future__ import annotations

from catboost import CatBoostRegressor
from lightgbm import LGBMRegressor
from sklearn.compose import ColumnTransformer, TransformedTargetRegressor
from sklearn.ensemble import RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LinearRegression
from sklearn.neural_network import MLPRegressor
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import OneHotEncoder, StandardScaler
from xgboost import XGBRegressor

from src.features.stage1_features import CATEGORICAL, NUMERIC

NAMES = ["linear_regression", "random_forest", "lightgbm", "xgboost", "catboost", "mlp"]
NEEDS_IMPUTATION = ("linear_regression", "mlp")   # the others accept missing values natively


def _pipeline(regressor, categorical: list[str], numeric: list[str], scale_numeric: bool = False,
              impute: bool = False) -> Pipeline:
    if impute:
        steps = [("impute", SimpleImputer(strategy="median", add_indicator=True))]
        if scale_numeric:
            steps.append(("scale", StandardScaler()))
        numbers = Pipeline(steps)
    else:
        numbers = StandardScaler() if scale_numeric else "passthrough"
    encode = ColumnTransformer([
        ("categories", OneHotEncoder(handle_unknown="ignore", sparse_output=False), categorical),
        ("numbers", numbers, numeric),
    ])
    return Pipeline([("encode", encode), ("model", regressor)])


def make_model(name: str, params: dict, seed: int, categorical: list[str] | None = None,
               numeric: list[str] | None = None, impute: bool = False, n_jobs: int = 1):
    """Unfitted model with fit(X, y) / predict(X) on a DataFrame holding the feature columns.

    Defaults are the Stage 1 features. `impute` fills missing numbers (median plus a
    missing-value flag) for the models that cannot take them natively.
    """
    categorical = CATEGORICAL if categorical is None else categorical
    numeric = NUMERIC if numeric is None else numeric
    params = dict(params)
    fill = impute and name in NEEDS_IMPUTATION
    if name == "linear_regression":
        return _pipeline(LinearRegression(**params), categorical, numeric, impute=fill)
    if name == "random_forest":
        return _pipeline(RandomForestRegressor(random_state=seed, n_jobs=-1, **params),
                         categorical, numeric)
    if name == "lightgbm":
        return _pipeline(LGBMRegressor(objective="regression", random_state=seed, n_jobs=n_jobs,
                                       verbose=-1, **params), categorical, numeric)
    if name == "xgboost":
        return _pipeline(XGBRegressor(objective="reg:squarederror", random_state=seed,
                                      n_jobs=n_jobs, **params), categorical, numeric)
    if name == "catboost":   # handles the categorical columns itself
        return CatBoostRegressor(loss_function="RMSE", cat_features=categorical,
                                 random_seed=seed, verbose=0, thread_count=n_jobs,
                                 allow_writing_files=False, **params)
    if name == "mlp":        # experimental
        if "hidden_layer_sizes" in params:
            params["hidden_layer_sizes"] = tuple(params["hidden_layer_sizes"])
        network = MLPRegressor(random_state=seed, max_iter=500, early_stopping=True,
                               n_iter_no_change=15, **params)
        return TransformedTargetRegressor(
            _pipeline(network, categorical, numeric, scale_numeric=True, impute=fill),
            transformer=StandardScaler())
    raise ValueError(f"unknown model {name!r}")


def make_quantile_model(alpha: float, params: dict, seed: int, categorical: list[str],
                        numeric: list[str], n_jobs: int = 1):
    """LightGBM quantile regressor for the alpha-quantile (used for prediction intervals)."""
    return _pipeline(LGBMRegressor(objective="quantile", alpha=alpha, random_state=seed,
                                   n_jobs=n_jobs, verbose=-1, **params), categorical, numeric)
