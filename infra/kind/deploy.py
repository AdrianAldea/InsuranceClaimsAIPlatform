"""Puts the whole platform on a Kubernetes cluster on this computer, from this repository alone.

    uv run python infra/kind/deploy.py                    install, or update after a change
    uv run python infra/kind/deploy.py --scripted-model   without Ollama: fixed answers (CI)
    uv run python infra/kind/deploy.py --delete           remove the cluster and its data

It needs Docker, kind, helm and kubectl, and runs next to the app from ``docker compose``:
other ports, other database. Every step prints the command it runs, so you can also type
them yourself. The steps are explained in docs/kubernetes.md.
"""

from __future__ import annotations

import argparse
import os
import shlex
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
CLUSTER = "claims"
CONTEXT = f"kind-{CLUSTER}"  # the name kind gives the cluster in kubectl's settings
NAMESPACE = "claims"
# Image name in compose.yaml: its name in the chart's values.
IMAGES = {
    "claims-ai-api": "api",
    "claims-ai-worker": "worker",
    "claims-ai-policy-service": "policyService",
    "claims-ai-web": "web",
}


def run(*command: str, stdin: str | None = None) -> None:
    print(f"\n> {shlex.join(command)}", flush=True)
    # Without this setting, Docker writes the build time into every image, and an image
    # that did not change would still get a new tag in load_images.
    settings = {**os.environ, "BUILDX_NO_DEFAULT_ATTESTATIONS": "1"}
    subprocess.run(command, cwd=REPO, check=True, input=stdin, text=True, env=settings)  # noqa: S603


def output(*command: str) -> str:
    result = subprocess.run(command, cwd=REPO, check=True, stdout=subprocess.PIPE, text=True)  # noqa: S603
    return result.stdout.strip()


def check_tools() -> None:
    missing = [tool for tool in ("docker", "kind", "helm", "kubectl") if not shutil.which(tool)]
    if missing:
        sys.exit(f"not installed: {', '.join(missing)}. docs/kubernetes.md, step 1, says how.")


def create_cluster() -> None:
    if CLUSTER not in output("kind", "get", "clusters").splitlines():
        run("kind", "create", "cluster", "--config", "infra/kind/cluster.yaml", "--wait", "3m")


def load_images() -> dict[str, str]:
    """Build the images and copy them into the cluster, which has its own image store.

    Each gets a tag made from its content. So a changed image has a new name, and Kubernetes
    restarts exactly the services whose image changed (with "latest" it would see no change).
    """
    # The project name is fixed, because COMPOSE_PROJECT_NAME would change the image names.
    run("docker", "compose", "-p", "claims-ai", "build", "api", "worker", "policy-service", "web")
    tagged = {}
    for name, value in IMAGES.items():
        content = output("docker", "image", "inspect", "--format", "{{.Id}}", name)
        tagged[value] = f"{name}:{content.removeprefix('sha256:')[:12]}"
        run("docker", "tag", name, tagged[value])
    run("kind", "load", "docker-image", "--name", CLUSTER, *tagged.values())
    return tagged


def start_scripted_model() -> None:
    """The model server of the end-to-end tests, instead of Ollama."""
    kubectl = ("kubectl", "--context", CONTEXT)
    script = output(
        *kubectl, "create", "configmap", "scripted-model", "--namespace", NAMESPACE,
        "--from-file", "e2e/model_server.py", "--dry-run=client", "--output", "yaml",
    )  # fmt: skip
    namespace = output(
        *kubectl, "create", "namespace", NAMESPACE, "--dry-run=client", "--output", "yaml"
    )
    run(*kubectl, "apply", "--filename", "-", stdin=f"{namespace}\n---\n{script}\n")
    run(*kubectl, "apply", "--filename", "infra/kind/scripted-model.yaml")


def install(images: dict[str, str], scripted_model: bool) -> None:
    settings = [f"--set=images.{name}={image}" for name, image in images.items()]
    if scripted_model:
        settings.append("--set=worker.OLLAMA_BASE_URL=http://model:11434/v1")
    # --wait: come back when every container is ready, and fail if that takes too long.
    run(
        "helm", "upgrade", "--install", "claims", "infra/helm/claims",
        "--kube-context", CONTEXT, "--namespace", NAMESPACE, "--create-namespace",
        "--values", "infra/kind/values.yaml", *settings,
        "--wait", "--timeout", "10m",
    )  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description="The claims platform on a local kind cluster")
    parser.add_argument("--scripted-model", action="store_true", help="fixed answers, no Ollama")
    parser.add_argument("--delete", action="store_true", help="remove the cluster and its data")
    options = parser.parse_args()
    check_tools()
    try:
        if options.delete:
            run("kind", "delete", "cluster", "--name", CLUSTER)
            return
        create_cluster()
        images = load_images()
        if options.scripted_model:
            start_scripted_model()
        install(images, options.scripted_model)
    except subprocess.CalledProcessError as error:
        sys.exit(f"\nThis command failed: {shlex.join(error.cmd)}")


if __name__ == "__main__":
    main()
