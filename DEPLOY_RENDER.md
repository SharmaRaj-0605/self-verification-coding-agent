# Deploy Veriforge on Render

1. Add `render.yaml`, `Dockerfile.render`, `deploy/start.sh`, and the updated API/agent files to the GitHub repository.
2. In Render, choose **New → Blueprint** and connect the Veriforge repository.
3. Render reads `render.yaml`, builds the Docker image, creates the web service and attaches a 1 GB persistent disk at `/data/veriforge`.
4. Enter `GEMINI_API_KEY` when Render asks. Never commit it to GitHub.
5. After deployment, open the service Environment page and copy the generated `VERIFORGE_PASSWORD`.
6. Open the Render URL and log in with username `raj` and that password.

Only the API/UI is public. Agent, indexing, verification and evaluation run privately inside the same Render service so they can share uploaded projects. Render does not provide a host Docker socket, so verification runs inside the Render container rather than a separate nested sandbox. Keep login enabled and only upload trusted projects.

The Blueprint uses the Starter plan because persistent disks are not available on the free web-service plan. Check Render pricing before confirming.
