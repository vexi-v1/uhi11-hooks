# usage: source env.sh <path-to-secrets-env-file>   (exports UHI_RPC_4663 without printing it)
UHI_RPC_4663="$(sed -n 's/^CHAINSTACK_RPC_4663=//p' "$1" | tr -d "\"'")"; export UHI_RPC_4663
