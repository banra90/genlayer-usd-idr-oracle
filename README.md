# GenLayer USD/IDR Oracle — Intelligent Contract

A standalone GenLayer intelligent contract that runs a live oracle agent: it receives
natural-language queries about the USD/IDR exchange rate, resolves them through the
GenLayer agent consensus (eq_principle prompt flow with two independent LLM generations),
and posts verifiable answers on-chain.

## Features
- Live FX oracle (USD/IDR) via external rate API + LLM consensus
- Multiple denominations (1 / 100 / 1k / 10k IDR display)
- Query history (last 10) stored on-chain
- Error taxonomies: [EXTERNAL], [LLM], [INTERNAL]

## Deployment
Deployed on GenLayer Studio testnet and used end-to-end: query in -> two independent
LLM generations agree -> answer settled on-chain.

## Usage
Deploy with the GenLayer Studio / genlayer CLI using py-genlayer.

## License
CC0-1.0 OR MIT OR Apache-2.0
