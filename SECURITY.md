# Security

`whatfires` reads files and never executes them. If you find a way to make it execute, import or
leak anything from a folder it scans (path tricks, symlinks, huge files, parser crashes), please
open a private security advisory on GitHub instead of a public issue.

It is a **checklist, not antivirus**. A clean result means none of the known auto-run places
(see [docs/WHAT-IT-CHECKS.md](docs/WHAT-IT-CHECKS.md)) look suspicious. It does not mean the code
is safe to run. For unknown code use a VM or a container.
