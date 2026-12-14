# Support site publication

The Pages source is GitHub Actions. The custom domain is support.tickertwister.com with HTTPS enforced in Settings → Pages. Keep the domain and DNS records in place.

## Before pushing

Stage only the files for the intended change. From the repository root, review the staged diff and run these checks with Git and Python 3.10 or later.

```sh
git diff --cached --stat
git diff --cached --check
python3 -B .github/scripts/pages.py staged
python3 -B -m unittest discover -s .github/scripts -v
```

This repository is public. Review every proposed file, including its text and metadata, **before** committing. A deployment check cannot prevent disclosure through Git history, pull requests or logs. If a credential is ever exposed, revoke it and address the exposure separately.

## Publication boundary

- The build checks the tracked file list and assembles a new `_site` from the named pages, stylesheet, verified icon and CNAME. Untracked files are never copied. Only the indexed public paths in `SITE` may enter the Pages artifact.
- The script checks internal links and anchors, rejects unsupported content, scans for common private references and credentials, and limits external links to reviewed destinations. The two NextGen reports accept only links within the same document. Automated checks cannot identify all private information or confirm redistribution rights.
- Review new paths and public destinations in `.github/scripts/pages.py` when adding content. Review the image and its metadata before updating its SHA-256. Keep administrative files outside the public file list.
- Pull requests run validation only. A push to main or a manual run on main uploads the validated site and deploys through the github-pages environment. Only the deployment job has Pages and OIDC write permissions.
- After deployment, the workflow checks the HTTP redirect, certificate-validated HTTPS responses and exact file contents. A mismatch after bounded retries fails the verification job. Investigate the public response and rerun verification after recovery. If needed, revert the affected change and publish the corrected revision. Verification does not automatically roll back a deployment.

## Maintenance

Actions use full commit hashes. Dependabot checks for Action updates every Monday. Review the upstream changes and any nested actions, confirm the runner versions and run the checks before merging an update. No automatic merging is configured by this workflow.
