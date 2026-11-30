#!/usr/bin/env python3
"""GitHub Achievements Tracker.

Reads only public GitHub data through the GitHub REST API (and, when a
token is available, the GraphQL API for Discussion accepted answers) and
renders a small Markdown section that can be embedded in a profile README
between <!-- ACHIEVEMENTS:START --> and <!-- ACHIEVEMENTS:END --> markers.

Standard library only. No dependencies, no network calls besides api.github.com.
Usage:
    python3 tracker.py --username liyihang866 [--token TOKEN] [--output achievements.md]
"""
import argparse
import json
import sys
import urllib.error
import urllib.parse
import urllib.request

API = "https://api.github.com"
# (label, current, next tier, how it is earned)
TIERS = {
    "pull_shark": [2, 16, 128, 1024],
    "galaxy_brain": [2, 8, 16, 32],
    "starstruck": [16, 128, 512, 4096],
    "pair_extraordinaire": [1, 10, 24, 48],
}


def get_json(url, token=None):
    req = urllib.request.Request(url, headers={
        "Accept": "application/vnd.github+json",
        "User-Agent": "github-achievements-tracker",
    })
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except urllib.error.HTTPError as e:
        print(f"warning: {url} -> HTTP {e.code}", file=sys.stderr)
        return None
    except Exception as e:  # network down, rate limited, etc.
        print(f"warning: {url} -> {e}", file=sys.stderr)
        return None


def search_count(query, token=None):
    """Total count for a GitHub search query. Returns None when unknown."""
    url = API + "/search/issues?q=" + urllib.parse.quote(query) + "&per_page=1"
    data = get_json(url, token)
    if data is None:
        return None
    return data.get("total_count")


def graphql(query, token):
    if not token:
        return None
    req = urllib.request.Request(API + "/graphql", data=json.dumps(
        {"query": query}).encode(), headers={
        "Accept": "application/vnd.github+json",
        "Content-Type": "application/json",
        "User-Agent": "github-achievements-tracker",
        "Authorization": f"Bearer {token}",
    }, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return json.load(resp)
    except Exception as e:
        print(f"warning: graphql -> {e}", file=sys.stderr)
        return None


def accepted_discussion_answers(username, token):
    """Count the user's Discussion comments marked as the answer.

    GraphQL: user.discussionComments(first:100, after:cursor) exposes
    isAnswer on each comment. We page through (max 500 comments) and
    count isAnswer=true, excluding answers in the user's own repos
    (Galaxy Brain only counts other people's repos).
    Returns None when it cannot be measured (e.g. no token).
    """
    if not token:
        return None
    count = 0
    cursor = None
    seen = 0
    while seen < 500:
        after = f', after: "{cursor}"' if cursor else ""
        q = (
            'query { user(login: "%s") { discussionComments(first: 100%s) {'
            ' pageInfo { hasNextPage endCursor }'
            ' nodes { isAnswer discussion { repository { owner { login } } } }'
            ' } } }' % (username, after)
        )
        data = graphql(q, token)
        try:
            conn = data["data"]["user"]["discussionComments"]
        except Exception:
            return None
        for node in conn.get("nodes") or []:
            seen += 1
            if not node.get("isAnswer"):
                continue
            try:
                owner = node["discussion"]["repository"]["owner"]["login"]
            except Exception:
                owner = None
            if owner and owner.lower() == username.lower():
                continue
            count += 1
        if not conn.get("pageInfo", {}).get("hasNextPage"):
            break
        cursor = conn["pageInfo"].get("endCursor")
        if not cursor:
            break
    return count


def owned_stars(username, token=None):
    """Stars on repositories the user created (forks excluded)."""
    total = 0
    page = 1
    while page <= 10:
        url = (API + f"/users/{username}/repos?type=owner&per_page=100&page={page}")
        data = get_json(url, token)
        if not data:
            return None if page == 1 else total
        if not isinstance(data, list) or not data:
            break
        for repo in data:
            if not repo.get("fork"):
                total += repo.get("stargazers_count", 0)
        if len(data) < 100:
            break
        page += 1
    return total


def progress(current, tiers):
    if current is None:
        return "unknown"
    for tier in tiers:
        if current < tier:
            return f"{current}/{tier}"
    return f"{current} (max tier)"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--username", required=True)
    ap.add_argument("--token", default=None)
    ap.add_argument("--output", default="achievements.md")
    args = ap.parse_args()
    u = args.username
    token = args.token

    merged_prs = search_count(f"type:pr author:{u} is:merged is:public", token)
    open_prs = search_count(f"type:pr author:{u} is:open is:public", token)
    # There is no reliable search qualifier for co-authored PRs, so do not
    # guess: Pair Extraordinaire is reported as unknown in v1.
    coauthored = None
    stars = owned_stars(u, token)
    accepted = accepted_discussion_answers(u, token)

    def fmt(v):
        return str(v) if v is not None else "unknown"

    lines = [
        "<!-- ACHIEVEMENTS:START -->",
        "## 🏆 GitHub Achievements",
        "",
        "Live counts from the public GitHub API. "
        "Tiers are the documented thresholds; "
        "`unknown` means the API could not measure it, not zero.",
        "",
        "| Achievement | Now | Next tier | How to earn it |",
        "| --- | --- | --- | --- |",
        f"| Pull Shark 🦈 | {fmt(merged_prs)} | {progress(merged_prs, TIERS['pull_shark'])} | 2 merged PRs in public repos |",
        f"| Galaxy Brain 🧠 | {fmt(accepted)} | {progress(accepted, TIERS['galaxy_brain'])} | 2 accepted answers in Discussions (not in Community) |",
        f"| Starstruck ⭐ | {fmt(stars)} | {progress(stars, TIERS['starstruck'])} | 16 stars on a repo you created (forks excluded) |",
        f"| Pair Extraordinaire 🤝 | {fmt(coauthored)} | {progress(coauthored, TIERS['pair_extraordinaire'])} | 1 co-authored merged PR |",
        f"| Open PRs | {fmt(open_prs)} | — | — |",
        "",
        "_Generated by tracker.py in this repo, from the public GitHub API._",
        "<!-- ACHIEVEMENTS:END -->",
        "",
    ]
    text = "\n".join(lines)
    with open(args.output, "w", encoding="utf-8") as f:
        f.write(text)
    print(text)


if __name__ == "__main__":
    main()
