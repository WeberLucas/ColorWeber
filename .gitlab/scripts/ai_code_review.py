#!/usr/bin/env python3
"""
Agente automático de Code Review para GitLab CI/CD usando a API do Google Gemini.

Suporta:
- Merge Requests (posta ou atualiza um comentário no MR)
- Push / Merge na branch padrão (posta comentário no commit)
- Execução manual via interface web do GitLab (exibe no log do job)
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
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

COMMENT_MARKER = "<!-- colorweber-ai-code-review -->"
DEFAULT_MODEL = "gemini-3.5-flash-lite"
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


def load_rules() -> str:
    for candidate in (Path(".gitlab/code-review-rules.md"), Path(".github/code-review-rules.md")):
        if candidate.is_file():
            return candidate.read_text(encoding="utf-8").strip()
    return (
        "Você é um revisor de código sênior especializado em Android/Kotlin/Jetpack Compose. "
        "Revise o diff em português (pt-BR), destacando bugs, riscos de segurança e melhorias práticas."
    )


def collect_diff(pipeline_source: str) -> tuple[str, str, str]:
    """Retorna (contexto_descritivo, stat_resumo, diff_completo)."""
    head_sha = os.environ.get("CI_COMMIT_SHA", "HEAD")

    if pipeline_source == "merge_request_event":
        mr_iid = os.environ.get("CI_MERGE_REQUEST_IID", "?")
        mr_title = os.environ.get("CI_MERGE_REQUEST_TITLE", "")
        mr_desc = os.environ.get("CI_MERGE_REQUEST_DESCRIPTION", "").strip()
        base_sha = (
            os.environ.get("CI_MERGE_REQUEST_DIFF_BASE_SHA")
            or os.environ.get("CI_MERGE_REQUEST_TARGET_BRANCH_SHA")
            or ""
        )

        if git_rev_exists(base_sha) and git_rev_exists(head_sha):
            diff_range = f"{base_sha}...{head_sha}"
            stat = run_git(["diff", "--stat", diff_range, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["diff", "--unified=3", diff_range, "--", ".", *IGNORED_PATHSPECS])
        else:
            stat = run_git(["show", "--stat", "--format=", head_sha, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["show", "--format=", "--unified=3", head_sha, "--", ".", *IGNORED_PATHSPECS])

        context = f"Evento: Merge Request !{mr_iid}\nTítulo: {mr_title}\n"
        if mr_desc:
            context += f"Descrição:\n{mr_desc[:2000]}\n"
        return context, stat.strip(), diff.strip()

    if pipeline_source == "push":
        before_sha = os.environ.get("CI_COMMIT_BEFORE_SHA", "")
        ref = os.environ.get("CI_COMMIT_REF_NAME", "")

        if git_rev_exists(before_sha) and git_rev_exists(head_sha):
            diff_range = f"{before_sha}..{head_sha}"
            stat = run_git(["diff", "--stat", diff_range, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["diff", "--unified=3", diff_range, "--", ".", *IGNORED_PATHSPECS])
            commits = run_git(["log", "--oneline", diff_range]).strip()
        else:
            stat = run_git(["show", "--stat", "--format=", head_sha, "--", ".", *IGNORED_PATHSPECS])
            diff = run_git(["show", "--format=", "--unified=3", head_sha, "--", ".", *IGNORED_PATHSPECS])
            commits = run_git(["log", "-1", "--oneline", head_sha]).strip()

        context = f"Evento: Push em `{ref}`\nCommits:\n{commits}\n"
        return context, stat.strip(), diff.strip()

    commits = run_git(["log", "-1", "--oneline", head_sha]).strip()
    stat = run_git(["show", "--stat", "--format=", head_sha, "--", ".", *IGNORED_PATHSPECS])
    diff = run_git(["show", "--format=", "--unified=3", head_sha, "--", ".", *IGNORED_PATHSPECS])
    context = f"Evento: {pipeline_source or 'local'}\nCommit analisado: {commits}\n"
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


def gitlab_request(
    method: str,
    path: str,
    token: str,
    payload: dict[str, Any] | None = None,
) -> Any:
    api_url = os.environ.get("CI_API_V4_URL", "https://gitlab.com/api/v4").rstrip("/")
    url = f"{api_url}{path}"
    data = json.dumps(payload).encode("utf-8") if payload is not None else None
    req = urllib.request.Request(
        url,
        data=data,
        method=method,
        headers={
            "PRIVATE-TOKEN": token,
            "Content-Type": "application/json",
            "User-Agent": "ColorWeber-AI-Code-Review",
        },
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read().decode("utf-8")
        return json.loads(raw) if raw else None


def post_or_update_mr_note(project_id: str, mr_iid: str, token: str, body: str) -> None:
    encoded_id = urllib.parse.quote(project_id, safe="")
    notes = gitlab_request(
        "GET",
        f"/projects/{encoded_id}/merge_requests/{mr_iid}/notes?per_page=100",
        token,
    )
    existing_id = None
    for note in notes or []:
        if COMMENT_MARKER in (note.get("body") or ""):
            existing_id = note.get("id")
            break

    if existing_id:
        gitlab_request(
            "PUT",
            f"/projects/{encoded_id}/merge_requests/{mr_iid}/notes/{existing_id}",
            token,
            {"body": body},
        )
        print(f"Comentário de review atualizado no MR !{mr_iid} (note_id={existing_id}).")
    else:
        gitlab_request(
            "POST",
            f"/projects/{encoded_id}/merge_requests/{mr_iid}/notes",
            token,
            {"body": body},
        )
        print(f"Comentário de review publicado no MR !{mr_iid}.")


def post_commit_comment(project_id: str, commit_sha: str, token: str, body: str) -> None:
    encoded_id = urllib.parse.quote(project_id, safe="")
    gitlab_request(
        "POST",
        f"/projects/{encoded_id}/repository/commits/{commit_sha}/comments",
        token,
        {"note": body},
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
    parser = argparse.ArgumentParser(description="Executa code review automático no GitLab CI com Gemini.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Apenas coleta o diff e exibe o resumo do prompt sem chamar a API nem comentar no GitLab.",
    )
    args = parser.parse_args()

    pipeline_source = os.environ.get("CI_PIPELINE_SOURCE", "")
    project_id = os.environ.get("CI_PROJECT_ID", "")
    commit_sha = os.environ.get("CI_COMMIT_SHA", "HEAD")
    gitlab_token = os.environ.get("GITLAB_TOKEN", "").strip()
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    model = os.environ.get("GEMINI_MODEL", DEFAULT_MODEL).strip() or DEFAULT_MODEL

    try:
        context, stat, diff = collect_diff(pipeline_source)
    except RuntimeError as exc:
        print(f"[aviso] Não foi possível coletar o diff do Git: {exc}", file=sys.stderr)
        return 0

    if not diff:
        print("Nenhuma alteração de código elegível encontrada para revisão neste pipeline.")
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
        print("=== DRY RUN: GitLab AI Code Review ===")
        print(f"Modelo configurado: {model}")
        print(f"Tamanho das regras: {len(rules)} chars")
        print(f"Tamanho do prompt:  {len(user_prompt)} chars (truncado={truncated})")
        print("--- Contexto ---")
        print(context)
        print("--- Stat ---")
        print(stat)
        return 0

    if not api_key:
        print(
            "AI Code Review não executado: a variável GEMINI_API_KEY não está configurada.\n"
            "Configure em: Settings -> CI/CD -> Variables -> GEMINI_API_KEY (Masked)."
        )
        return 0

    try:
        review_text = call_gemini(api_key, model, rules, user_prompt)
    except RuntimeError as exc:
        print(f"[aviso] Falha ao consultar a API Gemini (modo informativo): {exc}", file=sys.stderr)
        return 0

    final_markdown = build_final_comment(review_text, model, commit_sha, truncated)
    print(final_markdown)

    if not project_id or not gitlab_token:
        print(
            "\n[aviso] GITLAB_TOKEN não configurado; review exibido apenas no log do job.\n"
            "Para comentar automaticamente em MRs/commits, crie um Project Access Token (escopo api) "
            "e salve como variável GITLAB_TOKEN em Settings -> CI/CD -> Variables."
        )
        return 0

    try:
        if pipeline_source == "merge_request_event":
            mr_iid = os.environ.get("CI_MERGE_REQUEST_IID", "")
            if mr_iid:
                post_or_update_mr_note(project_id, mr_iid, gitlab_token, final_markdown)
        elif pipeline_source == "push" and commit_sha:
            post_commit_comment(project_id, commit_sha, gitlab_token, final_markdown)
    except urllib.error.HTTPError as exc:
        err_body = exc.read().decode("utf-8", errors="replace")
        print(
            f"[aviso] Não foi possível publicar o comentário no GitLab (HTTP {exc.code}): {err_body[:500]}",
            file=sys.stderr,
        )
    except urllib.error.URLError as exc:
        print(f"[aviso] Erro de rede ao publicar comentário no GitLab: {exc}", file=sys.stderr)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
