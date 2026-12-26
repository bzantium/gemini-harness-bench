"""Fit a small MLP to a noisy 1-D regression target with plain JAX."""
import jax
import jax.numpy as jnp


def make_data(key, n=512):
    kx, kn = jax.random.split(key)
    x = jax.random.uniform(kx, (n, 1), minval=-3.0, maxval=3.0)
    y = jnp.sin(x[:, 0]) + 0.3 * x[:, 0] + 0.05 * jax.random.normal(kn, (n,))
    return x, y


def init_params(key, sizes=(1, 64, 64, 1)):
    params = []
    for k, (m, n) in zip(jax.random.split(key, len(sizes) - 1), zip(sizes[:-1], sizes[1:])):
        w = jax.random.normal(k, (m, n)) * jnp.sqrt(2.0 / m)
        params.append((w, jnp.zeros(n)))
    return params


def forward(params, x):
    for w, b in params[:-1]:
        x = jax.nn.relu(x @ w + b)
    w, b = params[-1]
    return x @ w + b


def loss_fn(params, x, y):
    pred = forward(params, x)
    return jnp.mean((pred - y) ** 2)


@jax.jit
def step(params, x, y, lr=1e-2):
    loss, grads = jax.value_and_grad(loss_fn)(params, x, y)
    params = jax.tree_util.tree_map(lambda p, g: p - lr * g, params, grads)
    return params, loss


def train(seed=0, steps=3000):
    kd, kp = jax.random.split(jax.random.PRNGKey(seed))
    x, y = make_data(kd)
    params = init_params(kp)
    for i in range(steps):
        params, loss = step(params, x, y)
        if i % 500 == 0:
            print(f"step {i:5d}  loss {loss:.4f}")
    return params, x, y


if __name__ == "__main__":
    train()
