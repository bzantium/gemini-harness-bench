import jax.numpy as jnp

from train import forward, train


def test_fit_quality():
    params, x, y = train(seed=0, steps=3000)
    pred = forward(params, x).reshape(-1)
    r2 = 1.0 - jnp.mean((pred - y) ** 2) / jnp.var(y)
    assert r2 > 0.95, f"R^2 = {float(r2):.3f}"
