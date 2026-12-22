"""Records and notebooks: what a hash proves, and what it does not (standard library only)."""
import hashlib
import json
import pathlib
import tempfile


def write_sums(d):
    lines = [f"{hashlib.sha256(p.read_bytes()).hexdigest()}  {p.name}\n"
             for p in sorted(d.iterdir()) if p.name != "SHA256SUMS"]
    (d / "SHA256SUMS").write_text("".join(lines))


def verify(d):
    listed = {}
    for line in (d / "SHA256SUMS").read_text().splitlines():
        h, name = line.split("  ")
        listed[name] = h
    problems = [f"changed: {n}" for n, h in listed.items()
                if not (d / n).is_file() or hashlib.sha256((d / n).read_bytes()).hexdigest() != h]
    problems += [f"untracked: {p.name}" for p in d.iterdir() if p.name not in listed and p.name != "SHA256SUMS"]
    return problems or ["evidence intact"]


with tempfile.TemporaryDirectory() as tmp:
    run = pathlib.Path(tmp)
    result = {"run_id": "20261113T161233Z-demo", "status": "kernel_checked_correspondence_pending"}
    (run / "result.json").write_text(json.dumps(result, indent=2) + "\n")
    (run / "notebook.md").write_text("# Demo\n\nStatus: kernel_checked_correspondence_pending\n")
    write_sums(run)
    print("1. a fresh record:            ", verify(run))

    text = (run / "result.json").read_text().replace("pending", "approved")
    (run / "result.json").write_text(text)
    print("2. status edited by hand:     ", verify(run))

    (run / "result.json").write_text(text.replace("approved", "pending"))
    (run / "extra.log").write_text("added later\n")
    print("3. an extra file dropped in:  ", verify(run))

    (run / "extra.log").unlink()
    (run / "result.json").write_text(text)          # the forged 'approved' status, again
    write_sums(run)                                 # ...and a manifest rewritten to match
    print("4. forged, manifest rewritten:", verify(run))
    print("\nA matching hash says the file is the same file, nothing more. Case 4 verifies:")
    print("the defence against a consistent forgery is independent reproduction, not hashing.")
