#!/usr/bin/env bash
# Build and deploy the grade attestation program to Solana DEVNET, then write the 22 fixture attestations.
#   DEGENOS_DEVNET_KEYPAIR   fee payer / upgrade authority (throwaway devnet key, funded by a devnet faucet)
#   DEGENOS_PROGRAM_KEYPAIR  program id keypair (first deploy only; keep it outside the repo)
#   DEGENOS_DEVNET_RPC       defaults to https://api.devnet.solana.com; localhost is allowed for testing
# Needs the Solana CLI (cargo-build-sbf) and `pip install -r onchain/requirements-devnet.txt`.
set -euo pipefail
cd "$(dirname "$0")"
RPC="${DEGENOS_DEVNET_RPC:-https://api.devnet.solana.com}"
case "$RPC" in
  *mainnet*) echo "refusing mainnet RPC" >&2; exit 2 ;;
  https://api.devnet.solana.com|http://127.0.0.1:*|http://localhost:*) ;;
  *) echo "refusing RPC $RPC (devnet or localhost only)" >&2; exit 2 ;;
esac
KP="${DEGENOS_DEVNET_KEYPAIR:-$HOME/.secrets/degenos-devnet-deployer.json}"
PKP="${DEGENOS_PROGRAM_KEYPAIR:-$HOME/.secrets/degenos-devnet-program.json}"
OUT="$(realpath -m "${DEGENOS_ATTEST_OUT:-attestations.json}")"
cargo-build-sbf --manifest-path program/Cargo.toml --sbf-out-dir program/target/deploy
PID="$(solana-keygen pubkey "$PKP")"
echo "deployer $(solana-keygen pubkey "$KP") balance: $(solana balance -u "$RPC" -k "$KP")"
solana program deploy -u "$RPC" -k "$KP" --program-id "$PKP" program/target/deploy/degenos_grade_attest.so
cd .. && python3 -m onchain.attest --rpc "$RPC" --keypair "$KP" --program-id "$PID" --out "$OUT"
