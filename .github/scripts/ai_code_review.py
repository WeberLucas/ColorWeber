#!/usr/bin/env python3
"""
Agente automático de Code Review usando a API do Google Gemini.

Suporta:
- Pull Requests (posta ou atualiza um comentário no PR)
- Push / Merge na branch principal (posta comentário no commit)
- Execução manual via workflow_dispatch (publica no GitHub Step Summary)
- Execução local via --dry-run para testes sem consumir API
"""

from __future__ import annotations

import argparse
import datetime
import json
import os
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

COMMENT_MARKER = "<!-- colorweber-ai-code-review -->"
DEFAULT_MODEL = "gemini-2.5-flash"
MAX_DIFF_CHARS = 100_000
ZERO_SHA = "0" * 40

IGNORED_PATHSPECS = [
    ":!*.lock",
    ":!*.png",
    ":!*.jpg",
    ":!*.jpeg",
    ":!*.webp",
    ":!*.gif",
    ":!*.ico",
    ":!*.pdf",
    ":!*.jar",
    ":!*.apk",
    ":!*.aab",
    ":!*.so",
    ":!*.keystore",
    ":!*.jks",
    ":!gradle/wrapper/*",
    ":!.idea/*",
]


def run_git(args: list[str]) -> str:
    result = subprocess.run(
        ["git", *args],
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )
    if result.returncode != 0:
        raise RuntimeError(f"Erro ao executar git {' '.join(args)}: {result.stderr.strip()}")
    return result.stdout


def git_rev_exists(rev: str) -> bool:
    if not rev or rev == ZERO_SHA:
        return False
    result = subprocess.run(
        ["git", "cat-file", "-e", f"{rev}^{{commit}}"],
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def write_step_summary(markdown: str) -> None:
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    try:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(markdown + "\n")
    except OSError as exc:
        print(f"[aviso] Não foi possível escrever em GITHUB_STEP_SUMMARY: {exc}", file=sys.stderr)


def load_event_payload() -> dict[str, Any]:
    event_path = os.environ.get("GITHUB_EVENT_PATH")
    if not event_path or not Path(event_path).is_file():
        return {}
    with open(event_path, encoding="utf-8") as f:
        return json.load(f)


def load_rules() -> str:
    rules_path = Path(".github/code-review-rules.md")
    if rules_path.is_file():
        return rules_path.read_text(encoding="utf-8").strip()
    return (
        "Você é um revisor de código sênior especializado em Android/Kotlin/Jetpack Compose. "
        "Revise o diff em português (pt-BR), destacando bugs, riscos de segurança e melhorias práticas."
    )


def collect_diff(event_name: str, event: dict[str, Any]) -> tuple[str, str, str]:
    """Retorna (contexto_descritivo, stat_resumo, diff_completo)."""
    if event_name == "pull_request":
        pr = event.get("pull_request") or {}
        base_sha = (pr.get("base") or {}).get("sha", "")
        head_sha = (pr.get("head") or {}).get("sha", "HEAD")
        title = pr.get("title", "")
        body = (pr.get("body") or "").strip()

        if git_rev_exists(base_sha) and git_rev_exists(head_sha):
            diff_range = f"{base_sha}...{head_sha}"
            stat = run_git(["diff", "--stat", diff_range, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["diff", "--unified=3", diff_range, "--", ".", *IGNORED_PATHSPECS])
        else:
            stat = run_git(["show", "--stat", "--format=", head_sha, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["show", "--format=", "--unified=3", head_sha, "--", ".", *IGNORED_PATHSPECS])

        context = f"Evento: Pull Request #{pr.get('number', '?')}\nTítulo: {title}\n"
        if body:
            context += f"Descrição:\n{body[:2000]}\n"
        return context, stat.strip(), diff.strip()

    if event_name == "push":
        before_sha = event.get("before", "")
        after_sha = event.get("after") or os.environ.get("GITHUB_SHA", "HEAD")
        ref = event.get("ref") or os.environ.get("GITHUB_REF", "")

        if git_rev_exists(before_sha) and git_rev_exists(after_sha):
            diff_range = f"{before_sha}..{after_sha}"
            stat = run_git(["diff", "--stat", diff_range, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["diff", "--unified=3", diff_range, "--", ".", *IGNORED_PATHSPECS])
            commits = run_git(["log", "--oneline", diff_range]).strip()
        else:
            stat = run_git(["show", "--stat", "--format=", after_sha, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["show", "--format=", "--unified=3", after_sha, "--", ".", *IGNORED_PATHSPECS])
            commits = run_git(["log", "-1", "--oneline", after_sha]).strip()

        context = f"Evento: Push em `{ref}`\nCommits:\n{commits}\n"
        return context, stat.strip(), diff.strip()

    # workflow_dispatch ou execução local (--dry-run)
    head_sha = os.environ.get("GITHUB_SHA", "HEAD")
    commits = run_git(["log", "-1", "--oneline", head_sha]).strip()
    stat = run_git(["show", "--stat", "--format=", head_sha, "--", ".", *IGNORED_PATHSPECS])
    diff = run_git(["show", "--format=", "--unified=3", head_sha, "--", ".", *IGNORED_PATHSPECS])
    context = f"Evento: {event_name or 'local'}\nCommit analisado: {commits}\n"
    return context, stat.strip(), diff.strip()


def call_gemini(api_key: str, model: str, system_rules: str, user_prompt: str) -> str:
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
    payload = {
        "system_instruction": {
            "parts": [{"text": system_rules}],
        },
        "contents": [
            {
                "role": "user",
                "parts": [{"text": user_prompt}],
            }
        ],
        "generationConfig": {
            "temperature": 0.2,
            "maxOutputTokens": 4096,
        },
    }

    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            body = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"Erro HTTP {exc.code} na API Gemini: {err_body[:1000]}") from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Erro de conexão com a API Gemini: {exc}") from exc

    candidates = body.get("candidates") or []
    if not candidates:
        raise RuntimeError(f"Resposta da API Gemini sem candidatos: {json.dumps(body)[:500]}")

    parts = (candidates[0].get("content") or {}).get("parts") or []
    text = "".join(part.get("text", "") for part in parts).strip()
    if not text:
        raise RuntimeError("A API Gemini retornou uma resposta vazia.")
    return text


def github_request(
    method: str,
    path: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> Any:
    api_url = os.environ.get("GITHUB_API_URL", "https://api.github.com").rstrip("/")
    url = f"{api_url}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "Accept": "application/vnd.github+json",
            "Authorization": f"Bearer {token}",
            "X-GitHub-Api-Version": "2022-11-28",
            "Content-Type": "application/json",
            "User-Agent": "ColorWeber-AI-Code-Review",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def post_or_update_pr_comment(repo: str, pr_number: int, token: str, body: str) -> None:
    comments = github_request(
        "GET",
        f"/repos/{repo}/issues/{pr_number}/comments?per_page=100",
        token,
    )
    existing_id = None
    for comment in comments or []:
        if COMMENT_MARKER in (comment.get("body") or ""):
            existing_id = comment.get("id")
            break

    if existing_id:
        github_request(
            "PATCH",
            f"/repos/{repo}/issues/comments/{existing_id}",
            token,
            {"body": body},
        )
        print(f"Comentário de review atualizado no PR #{pr_number} (id={existing_id}).")
    else:
        github_request(
            "POST",
            f"/repos/{repo}/issues/{pr_number}/comments",
            token,
            {"body": body},
        )
        print(f"Comentário de review publicado no PR #{pr_number}.")


def post_commit_comment(repo: str, commit_sha: str, token: str, body: str) -> None:
    comments = github_request(
        "GET",
        f"/repos/{repo}/commits/{commit_sha}/comments?per_page=100",
        token,
    )
    for comment in comments or []:
        if COMMENT_MARKER in (comment.get("body") or ""):
            comment_id = comment.get("id")
            github_request(
                "PATCH",
                f"/repos/{repo}/comments/{comment_id}",
                token,
                {"body": body},
            )
            print(f"Comentário de review atualizado no commit {commit_sha[:7]} (id={comment_id}).")
            return

    github_request(
        "POST",
        f"/repos/{repo}/commits/{commit_sha}/comments",
        token,
        {"body": body},
    )
    print(f"Comentário de review publicado no commit {commit_sha[:7]}.")


def build_final_comment(review_text: str, model: str, commit_sha: str, truncated: bool) -> str:
    now_utc = datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%d %H:%M UTC")
    short_sha = commit_sha[:7] if commit_sha and commit_sha != "HEAD" else "HEAD"
    trunc_note = (
        "\n> **Nota:** o diff era muito grande e foi truncado automaticamente para caber no limite de revisão.\n"
        if truncated
        else ""
    )
    return (
        f"{COMMENT_MARKER}\n"
        f"## AI Code Review (`{short_sha}`)\n"
        f"{trunc_note}\n"
        f"{review_text}\n\n"
        f"---\n"
        f"*Revisão automática gerada por `{model}` em {now_utc} • Modo informativo (não bloqueia merge).*"
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Executa code review automático com Gemini.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Apenas coleta o diff e exibe o resumo do prompt sem chamar a API nem comentar no GitHub.",
    )
    args = parser.parse_args()

    event_name = os.environ.get("GITHUB_EVENT_NAME", "")
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL
    event = load_event_payload()

    try:
        context, stat, diff = collect_diff(event_name, event)
    except RuntimeError as exc:
        msg = f"## AI Code Review\n\nNão foi possível coletar o diff do Git:\n```\n{exc}\n```"
        print(msg, file=sys.stderr)
        write_step_summary(msg)
        return 0

    if not diff:
        msg = "## AI Code Review\n\nNenhuma alteração de código elegível encontrada para revisão neste evento."
        print(msg)
        write_step_summary(msg)
        return 0

    truncated = False
    if len(diff) > MAX_DIFF_CHARS:
        diff = diff[:MAX_DIFF_CHARS] + "\n... [diff truncado por tamanho] ..."
        truncated = True

    rules = load_rules()
    user_prompt = (
        f"{context}\n"
        f"### Arquivos alterados\n```\n{stat}\n```\n\n"
        f"### Git Diff\n```diff\n{diff}\n```\n"
    )

    if args.dry_run:
        print("=== DRY RUN: AI Code Review ===")
        print(f"Modelo configurado: {model}")
        print(f"Tamanho das regras: {len(rules)} chars")
        print(f"Tamanho do prompt:  {len(user_prompt)} chars (truncado={truncated})")
        print("--- Contexto ---")
        print(context)
        print("--- Stat ---")
        print(stat)
        return 0

    if not api_key:
        msg = (
            "## AI Code Review não executado\n\n"
            "O secret `GEMINI_API_KEY` não está configurado neste repositório.\n\n"
            "Para ativar:\n"
            "1. Gere uma chave gratuita no [Google AI Studio](https://aistudio.google.com/apikey).\n"
            "2. No GitHub, acesse **Settings → Secrets and variables → Actions → New repository secret**.\n"
            "3. Crie o secret com o nome `GEMINI_API_KEY` e cole sua chave."
        )
        print(msg)
        write_step_summary(msg)
        return 0

    try:
        review_text = call_gemini(api_key, model, rules, user_prompt)
    except RuntimeError as exc:
        msg = (
            "## AI Code Review — Falha ao consultar o Gemini\n\n"
            f"O review automático falhou, mas o workflow foi mantido sem erro (modo informativo).\n\n"
            f"Detalhes:\n```\n{exc}\n```"
        )
        print(msg, file=sys.stderr)
        write_step_summary(msg)
        return 0

    if event_name == "pull_request":
        commit_sha = ((event.get("pull_request") or {}).get("head") or {}).get("sha", "")
    elif event_name == "push":
        commit_sha = event.get("after") or os.environ.get("GITHUB_SHA", "")
    else:
        commit_sha = os.environ.get("GITHUB_SHA", "")

    final_markdown = build_final_comment(review_text, model, commit_sha, truncated)
    write_step_summary(final_markdown)

    if not repo or not token:
        print(final_markdown)
        return 0

    try:
        if event_name == "pull_request":
            pr_number = (event.get("pull_request") or {}).get("number")
            if pr_number:
                post_or_update_pr_comment(repo, int(pr_number), token, final_markdown)
        elif event_name == "push" and commit_sha:
            post_commit_comment(repo, commit_sha, token, final_markdown)
        else:
            print("Review publicado no GitHub Step Summary.")
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        print(
            f"[aviso] Não foi possível publicar o comentário no GitHub (HTTP {exc.code}): {err_body[:500]}",
            file=sys.stderr,
        )
    except urllib.error.URLError as exc:
        print(f"[aviso] Erro de rede ao publicar comentário no GitHub: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
