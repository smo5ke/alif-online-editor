# Alif 5.4.0 cloud runtime

The static Next.js editor remains at the root of this repository and retains its existing GitHub Pages workflow. This independent Docker service implements the existing WebSocket protocol at / for that editor: run(code), input(text), output(text), error(text), done. Clients can send stop before closing to avoid proxy delays. Disconnecting still stops execution.

## Render deployment

* Repository: smo5ke/alif-online-editor
* Branch: alif-5.4-runtime for staging, main for production.
* Root Directory: runtime
* Runtime: Docker
* Dockerfile Path: ./Dockerfile
* Docker Build Context Directory: .
* Docker Command: leave blank (uses the Dockerfile CMD).
* Health Check Path: /health
* PORT: provided by Render, fallback 10000.

The existing alif-playground service uses a public Git URL. Check the deployed commit after merges and use Manual Deploy if automatic deployments are unavailable. Keep the previous live image available for rollback.

Source is pinned to the official alifcommunity/Alif commit 76c50acf5f2504a59e0c516f5c83e097033d1c4a; its AlifVersion.h specifies 5.4.0. The provided Windows executable is not used. Docker builds a Linux interpreter with the official standard library. The build checks the version and a real Alif print. On startup, the service only listens after an actual Arabic program runs inside the sandbox and receives input.

## Tests

`python -m unittest -v test_server` (requires requirements.txt, Linux). These are transport and process-lifecycle tests using a mock runner; they are not Alif conformance tests. Docker build runs the tests and actual runtime smoke. Render logs must show successful real isolated interactive startup before promotion. The CI container drops CAP_KILL to exercise cancellation with the same UID restrictions as Render.

## Isolation and hosting limitations

A private cancellation pipe connects the server to an unprivileged supervisor. The interpreter never inherits the control pipe. Each process is started in a fresh chroot with a read-only, root-owned runtime and script, then drops to UID/GID 65534; seccomp denies networking, process creation, and several kernel interfaces. No application secrets are passed to the interpreter. There are CPU, virtual memory, file-size, output, input and elapsed-time limits and one concurrent run. User filesystem writes, networking and process spawning are intentionally unavailable. This is a defense-in-depth candidate, not a formally audited multi-tenant sandbox. If Render disallows chroot, privilege dropping, or installing seccomp, the startup check fails closed; do not remove these protections to make the deploy pass. A separate dedicated sandbox service is the alternative. Test the real build, isolation behavior and resource consumption on Render prior to public use.
