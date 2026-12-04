#!/usr/bin/env python3
"""Public-GitHub project audit. No tokens required for public repositories."""
import json, os, re, time, urllib.request, urllib.error
from datetime import datetime, timezone, timedelta
from pathlib import Path

API = "https://api.github.com"
HEADERS = {"Accept":"application/vnd.github+json", "X-GitHub-Api-Version":"2022-11-28",
           "User-Agent":"Autoplayer-Benchmark/0.1"}
TOKEN = os.getenv("GITHUB_TOKEN")
if TOKEN:
    HEADERS["Authorization"] = f"Bearer {TOKEN}"

def get(path):
    req = urllib.request.Request(API + path, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=25) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        if e.code == 404: return None
        raise RuntimeError(f"GitHub API {e.code}: {path}") from e

def age_days(iso):
    if not iso: return None
    return max(0, (datetime.now(timezone.utc)-datetime.fromisoformat(iso.replace("Z","+00:00"))).days)

def clamp(x, lo=0, hi=100): return max(lo, min(hi, x))

def classify_commit(msg):
    s = msg.lower()
    if re.search(r'\b(readme|docs?|donat|sponsor|translation|typo|chore:.*release)\b', s): return "maintenance"
    if re.search(r'\b(fix|bug|crash|freeze|hang|stuck|regression|correct|repair)\b', s): return "fix"
    if re.search(r'\b(test|ci|workflow|build|lint|coverage)\b', s): return "quality"
    if re.search(r'\b(perf|optim|faster|memory|latency)\b', s): return "performance"
    if re.search(r'\b(add|implement|feature|support|introduc|enable|editor|android|linux|macos)\b', s): return "feature"
    return "other"

def audit(repo):
    meta = get(f"/repos/{repo}")
    if not meta: return {"repo":repo,"error":"Repository not found or inaccessible"}
    releases = get(f"/repos/{repo}/releases?per_page=100") or []
    commits = get(f"/repos/{repo}/commits?per_page=100") or []
    contents = get(f"/repos/{repo}/contents") or []
    root_names = {x.get("name","").lower() for x in contents if isinstance(x,dict)}
    workflows = get(f"/repos/{repo}/contents/.github/workflows")
    has_ci = bool(workflows)
    has_tests = any(x in root_names for x in ("tests","test","spec")) or any("test" in x for x in root_names)
    commit_types = {"feature":0,"fix":0,"performance":0,"quality":0,"maintenance":0,"other":0}
    for c in commits:
        msg = c.get("commit",{}).get("message","").splitlines()[0]
        commit_types[classify_commit(msg)] += 1
    published = [r for r in releases if r.get("published_at")]
    latest_release = max(published, key=lambda x:x["published_at"]) if published else None
    latest_commit = commits[0].get("commit",{}).get("committer",{}).get("date") if commits else None
    release_age = age_days(latest_release.get("published_at")) if latest_release else None
    commit_age = age_days(latest_commit) if latest_commit else None

    # These are repository-observable signals, not proof of runtime quality.
    release_score = 100 if release_age is not None and release_age <= 14 else 85 if release_age is not None and release_age <= 45 else 65 if release_age is not None and release_age <= 120 else 40 if release_age is not None else 20
    active_score = 100 if commit_age is not None and commit_age <= 7 else 85 if commit_age is not None and commit_age <= 30 else 65 if commit_age is not None and commit_age <= 90 else 35 if commit_age is not None else 10
    meaningful = sum(commit_types[k] for k in ("feature","fix","performance","quality"))
    total = max(1, sum(commit_types.values()))
    meaningful_ratio = meaningful / total
    update_efficiency = clamp(35 + 65*meaningful_ratio)
    quality_signals = (35 if has_ci else 0) + (35 if has_tests else 0) + (15 if meta.get("license") else 0) + (15 if meta.get("security_and_analysis") else 0)
    # Confidence reflects evidence breadth, not the project's quality.
    confidence = "high" if len(commits)>=30 and (has_ci or has_tests) else "medium" if len(commits)>=10 else "low"

    # Conservative public-metadata score. MIDI accuracy is deliberately unscored until
    # identical executable test harnesses exist for every supported target.
    activity = 0.55*active_score + 0.45*release_score
    score = round(0.55*activity + 0.30*update_efficiency + 0.15*quality_signals, 1)
    return {
        "name":repo.split("/")[-1], "repo":repo, "url":meta.get("html_url"),
        "description":meta.get("description"), "stars":meta.get("stargazers_count",0),
        "forks":meta.get("forks_count",0), "license":(meta.get("license") or {}).get("spdx_id"),
        "default_branch":meta.get("default_branch"), "releases_total":len(releases),
        "latest_release":latest_release.get("tag_name") if latest_release else None,
        "latest_release_date":latest_release.get("published_at") if latest_release else None,
        "latest_release_age_days":release_age, "latest_commit_date":latest_commit,
        "latest_commit_age_days":commit_age, "commits_sampled":len(commits),
        "commit_types_sampled":commit_types, "has_ci_workflows":has_ci, "has_test_folder":has_tests,
        "activity_score":round(activity,1), "update_efficiency_signal":round(update_efficiency,1),
        "engineering_signals":quality_signals, "provisional_score":score,
        "confidence":confidence,
        "limitations":["No executable MIDI playback was tested",
                       "Commit classification is heuristic and may misclassify messages",
                       "GitHub metadata does not prove reliability or timing accuracy"]
    }

def main():
    projects=json.loads(Path("config/projects.json").read_text(encoding="utf-8"))
    results=[]
    for p in projects:
        try:
            item=audit(p["repo"])
            item["display_name"]=p["name"]
            item["categories"]=p["category"]
            results.append(item)
            print(f"OK {p['repo']}: {item.get('provisional_score','?')}")
        except Exception as e:
            results.append({"repo":p["repo"],"display_name":p["name"],"error":str(e)})
            print(f"ERROR {p['repo']}: {e}")
        time.sleep(0.8)
    results.sort(key=lambda x:x.get("provisional_score",-1), reverse=True)
    report={"generated_at":datetime.now(timezone.utc).isoformat(),
            "method":"GitHub public-metadata MVP; not a runtime benchmark",
            "projects":results}
    Path("docs/report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding="utf-8")
    rows=[]
    for i,p in enumerate(results,1):
        if "error" in p: continue
        rows.append(f"<tr><td>{i}</td><td><a href='{p.get('url','#')}'>{p.get('display_name')}</a></td><td>{p.get('provisional_score')}</td><td>{p.get('confidence')}</td><td>{p.get('latest_release') or '—'}</td><td>{p.get('latest_release_age_days') if p.get('latest_release_age_days') is not None else '—'}</td></tr>")
    html="""<!doctype html><html lang="ru"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>Autoplayer Benchmark</title>
<style>body{font:16px system-ui;max-width:1000px;margin:40px auto;padding:0 18px;background:#10141c;color:#e8edf5}h1{font-size:30px}p{color:#aab6c8}table{width:100%;border-collapse:collapse;background:#171e29;border-radius:12px;overflow:hidden}th,td{text-align:left;padding:13px;border-bottom:1px solid #2a3545}th{color:#9fb2ca}a{color:#8fc5ff}.note{padding:14px;border:1px solid #46536a;border-radius:10px;margin:20px 0}</style>
<h1>Autoplayer Benchmark</h1><p>Автоматический аудит публичных данных GitHub</p>
<div class="note">Это предварительный рейтинг активности и инженерных сигналов, а не измерение точности воспроизведения MIDI. Для объективной оценки точности нужны одинаковые тесты запущенных программ.</div>
<table><thead><tr><th>#</th><th>Проект</th><th>Баллы</th><th>Уверенность</th><th>Последний релиз</th><th>Дней с релиза</th></tr></thead><tbody>""" + "".join(rows) + """</tbody></table>
<p id="stamp"></p><script>fetch('report.json').then(r=>r.json()).then(d=>document.getElementById('stamp').textContent='Обновлено: '+d.generated_at)</script></html>"""
    Path("docs/index.html").write_text(html,encoding="utf-8")
if __name__=="__main__": main()
