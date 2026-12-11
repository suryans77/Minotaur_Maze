#!/usr/bin/env bash
# Create ansible/group_vars/all/vault.yml, encrypted with Ansible Vault
# (AES-256, FR-D-20), from the credentials that already exist in the
# repository's git-ignored .env. Nothing is generated and nothing changes:
# the same values move into the vault.
#
#   ansible/scripts/vault-init.sh --vault-password-file ~/.config/minotaur/vault-pass
#
# The vault password file must exist, be readable only by you (chmod 600),
# and live OUTSIDE the repository. Create it with, for example:
#
#   install -d -m 700 ~/.config/minotaur
#   ( umask 077; openssl rand -base64 32 > ~/.config/minotaur/vault-pass )
#
# Jenkins gets the same password as a "Secret file" credential with id
# `ansible-vault-password` (FR-D-21).
#
# No secret value is ever printed. The plaintext only exists in a private
# temporary file (mode 600, removed on exit) while ansible-vault encrypts it.
# The script refuses to overwrite an existing vault.yml unless --force.
set -Eeuo pipefail

usage() { sed -n '2,24p' "$0" | sed 's/^# \{0,1\}//'; exit "${1:-0}"; }

password_file="${ANSIBLE_VAULT_PASSWORD_FILE:-}"
force=0
while [ $# -gt 0 ]; do
    case "$1" in
        --vault-password-file) password_file="${2:-}"; shift 2 ;;
        --force) force=1; shift ;;
        -h|--help) usage 0 ;;
        *) echo "unknown argument: $1" >&2; usage 2 ;;
    esac
done

repo=$(cd "$(dirname "$0")/../.." && pwd)
env_file="$repo/.env"
vault="$repo/ansible/group_vars/all/vault.yml"

[ -n "$password_file" ] || { echo "give --vault-password-file <file> (outside the repository)" >&2; exit 2; }
[ -f "$password_file" ] || { echo "no vault password file at $password_file" >&2; exit 2; }
case "$(realpath "$password_file")" in
    "$repo"/*) echo "the vault password file must live outside the repository" >&2; exit 2 ;;
esac
perm=$(stat -c '%a' "$password_file")
[ "$perm" = 600 ] || [ "$perm" = 400 ] || { echo "chmod 600 $password_file (it is $perm)" >&2; exit 2; }
[ -f "$env_file" ] || { echo "no $env_file to read the existing credentials from" >&2; exit 2; }
if [ -e "$vault" ] && [ "$force" -ne 1 ]; then
    echo "$vault exists; edit it with ansible-vault edit, or pass --force to recreate it" >&2
    exit 2
fi
command -v ansible-vault >/dev/null || { echo "ansible-vault not found" >&2; exit 2; }

# KEY in .env -> vault variable. Values are read, never echoed.
declare -A map=(
    [ELASTIC_PASSWORD]=vault_elastic_password
    [KIBANA_SYSTEM_PASSWORD]=vault_kibana_system_password
    [LOGSTASH_INTERNAL_PASSWORD]=vault_logstash_internal_password
    [KIBANA_ENCRYPTION_KEY]=vault_kibana_encryption_key
    [KIBANA_SECURITY_ENCRYPTION_KEY]=vault_kibana_security_encryption_key
    [JENKINS_USER]=vault_jenkins_user
    [JENKINS_API_TOKEN]=vault_jenkins_api_token
)
required=(ELASTIC_PASSWORD KIBANA_SYSTEM_PASSWORD LOGSTASH_INTERNAL_PASSWORD
          KIBANA_ENCRYPTION_KEY KIBANA_SECURITY_ENCRYPTION_KEY)

value_of() {  # last assignment of $1 in .env, without surrounding quotes
    sed -n "s/^$1=//p" "$env_file" | tail -n 1 | sed -e 's/^"\(.*\)"$/\1/' -e "s/^'\(.*\)'$/\1/"
}

tmpdir=$(mktemp -d)
chmod 700 "$tmpdir"
trap 'rm -rf "$tmpdir"' EXIT
plain="$tmpdir/vault.yml"
( umask 077; : > "$plain" )

{
    echo "# Ansible Vault (FR-D-20). Created by ansible/scripts/vault-init.sh from .env."
    echo "# Template and meaning of each variable: ansible/vault.example.yml"
} >> "$plain"
missing=()
for key in "${!map[@]}"; do
    value=$(value_of "$key")
    if [ -z "$value" ]; then
        for r in "${required[@]}"; do [ "$r" = "$key" ] && missing+=("$key"); done
        value=""
    fi
    # A JSON string is valid YAML, so the value may hold any character. It is
    # passed in the environment of a child process, never on a command line.
    printf '%s: %s\n' "${map[$key]}" \
        "$(VALUE="$value" python3 -c 'import json, os; print(json.dumps(os.environ["VALUE"]))')" >> "$plain"
done
for optional in vault_notify_telegram_token vault_notify_telegram_chat_id vault_ngrok_authtoken; do
    printf '%s: ""\n' "$optional" >> "$plain"
done
if [ "${#missing[@]}" -gt 0 ]; then
    echo "missing in .env (required): ${missing[*]}" >&2
    exit 1
fi

ansible-vault encrypt --vault-password-file "$password_file" --output "$vault" "$plain" >/dev/null
chmod 644 "$vault"
head -n 1 "$vault"   # $ANSIBLE_VAULT;1.1;AES256
echo "wrote $vault ($(wc -l < "$vault") lines of ciphertext)."
echo "check it with: ansible-vault view $vault --vault-password-file $password_file"
