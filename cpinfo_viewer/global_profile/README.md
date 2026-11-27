# Global profile

The shared profile everyone gets by default. It sits on top of the built-in rules (Check Point's
DiagnosticsView XMLs when configured, else the starter profile) and ships with cpinfo-viewer.

- The files here are DiagnosticsView-style `.user.xml` files, so DiagnosticsView can import them too
  (it ignores cpinfo-viewer's extra attributes such as `auto_words` and `<exclude>`).
- Edit it in the browser (Categories page, profile `global`). Saving writes these files, so on a server
  that runs from a git checkout the changes show up in `git diff`; commit them to share them.
- Every save is also kept as a version in the server's history (Categories > History).
- This folder is public. Never put customer names, IP addresses or case details in it.
- A server that cannot write here (for example a plain Docker image) shows `global` as read-only.
  Set `CPV_GLOBAL_DIR` to a writable copy of this folder (for Docker, mount it) to edit it.
