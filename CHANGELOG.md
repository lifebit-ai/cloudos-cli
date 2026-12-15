## lifebit-ai/cloudos-cli: changelog

## v2.103.0 (2026-12-15)

### Feat:

- New `datasets upload` command uploads a file from your computer to a project's File Explorer (AWS workspaces only), using S3 multipart upload. Files up to S3's 5 TiB object maximum are supported. It stops before sending any data if the destination already has an item with the same name
- New `datasets download` command downloads a File Explorer file to your computer (AWS and Azure workspaces). `--overwrite`/`-f` is needed to replace an existing local file
- Both commands check the workspace's Airlock policy first: upload stops when importing from your computer is disabled or imports must be scanned (Airlock-In), and download stops whenever Airlock is enabled, as the platform rejects all API-key downloads then. Both show a progress bar, print the item's virtual path, and print its `s3://` or `az://` location with `--show-storage-path`

### Fix:

- `datasets` commands given a path outside `Data/` now explain that user-uploaded data lives under `Data/` and suggest the corrected path, with the same wording in `mkdir`, `mv`, `cp`, `rename`, `rm` and `upload`. `mkdir` no longer accepts paths such as `Dataxyz/...`, and prints the new folder's virtual path

## v2.102.0 (2026-12-07)

### Feat:

- `job run`, `job clone` and `job resume` get the supported Nextflow versions from Lifebit Platform (`GET /api/v1/jobs/nextflow/versions`) for the execution platform, instead of a fixed list in the CLI. A version added to Lifebit Platform, such as `26.04.6` on AWS, can be used without a CLI release
- `--nextflow-version` takes any value; an unsupported version stops with an error that lists the versions Lifebit Platform supports
- The allowlist of `--environment-variable` (names and allowed values for each Nextflow version) comes from the same endpoint
- If the versions can't be fetched, the CLI shows a warning and uses its built-in list, which now includes `26.04.6`
- Python SDK: `Job.send_job(..., nextflow_versions=...)`, `Cloudos.get_nextflow_versions()` and `cloudos_cli.utils.nextflow_version.fetch_nextflow_versions()`

### Fix:

- `--nextflow-version 26.04.6` was rejected on AWS
- `--nextflow-version latest` used 25.10.4 instead of the newest version Lifebit Platform supports (`26.04.6` on AWS)
- `job clone` and `job resume` sent `latest` to the API unresolved; it is now resolved to the newest supported version
- `job clone` and `job resume` of a Lifebit Platform Workflow job now keep its fixed Nextflow version (22.10.8, or 22.11.1-edge on Azure) and reject `--environment-variable`, as `job run` does
- The request for the supported Nextflow versions has a timeout (10 s to connect, 30 s to read, 2 retries), so a server that doesn't answer leads to the built-in list instead of a hang
- A non-JSON response, an entry without a valid `version`, or an invalid `allowedValues` or `defaultVersion` from the versions endpoint leads to the built-in list instead of an error
- Without `--nextflow-version`, user-imported workflows on AWS keep using 24.04.4 while Lifebit Platform supports it, and its default version otherwise
- When a Lifebit Platform Workflow runs with its fixed Nextflow version (22.10.8, or 22.11.1-edge on Azure) instead of the requested one, the warning now shows the requested version

## v2.101.1 (2026-12-01)

### Fix:

- The Docker image (`quay.io/lifebitaiorg/cloudos-cli:v2.101.1` and `:latest`) now runs as an Azure Batch task container. Nextflow's Azure Batch executor mounts the node's `/etc/ssl/certs` and `/etc/pki` read-only into the container; in the UBI-based v2.101.0 image `/etc/ssl/certs` is a link into `/etc/pki`, so the container couldn't start (Nextflow: "Cannot read exit status"), and OpenSSL would have lost its config, and FIPS mode. `/etc/ssl/certs` is now a directory with a copy of the CA bundle, OpenSSL reads `/usr/local/etc/ssl/openssl.cnf` (`OPENSSL_CONF`), and `SSL_CERT_FILE`, `CURL_CA_BUNDLE` and `GIT_SSL_CAINFO` are `/etc/ssl/certs/ca-certificates.crt` (`requests`, and so the CLI, reads `CURL_CA_BUNDLE`). rpm is kept out of `/etc/ssl/certs`, so `dnf` can still update `ca-certificates`; images built `FROM` this one must re-run `fips-azure-batch-compat` after their own `dnf` or `update-ca-trust` steps. See `docker/fips/README.md`. The CLI code is unchanged

## v2.101.0 (2026-11-16)

### Feat:

- The Docker image (`quay.io/lifebitaiorg/cloudos-cli:v2.101.0` and `:latest`) is now built for FIPS: every HTTPS call the CLI makes goes through Red Hat's OpenSSL FIPS provider when the host is in FIPS mode: module `3.0.7-cda111b5812c30d4`, on FIPS 140-3 certificate CMVP #5573, whose tested environments are RHEL 9 (validation on RHEL 10 is unconfirmed: Red Hat lists RHEL 10.2 as TBD). On other hosts every algorithm OpenSSL offers works, except `hashlib.blake2b`/`blake2s` and `hashlib.new("blake2b")`, which raise `ValueError` on every host (CPython's `_blake2` is removed); use `hashlib.new("blake2b512")`/`hashlib.new("blake2s256")` instead. See `docker/fips/README.md`
- `docker/fips/smoketest.sh` checks the image in forced FIPS mode (`OPENSSL_FORCE_FIPS_MODE=1`): the CLI starts, Python only loads the system `libcrypto`, the certified provider is installed and loads, and MD5, HMAC-MD5 and BLAKE2 are refused. The release and the PR image scan run it, so a dependency change that undoes the FIPS hardening fails the build

### Breaking (Docker image only):

- The image is based on Red Hat UBI 10.3 instead of `condaforge/miniforge3` (Ubuntu 24.04). Ubuntu tools such as `apt-get`, `dpkg`, `perl`, `cmp`/`diff` and `hostname` are no longer in the image, nor are `wget`, `git` and `tini`, which the `condaforge/miniforge3` base added (`curl` is there). Images built on top of it must install OS packages with `dnf`, and pipelines that run their own shell commands in it need checking for these tools
- Python 3.13 instead of 3.14 in the image, the newest version whose hashing can be kept inside the FIPS module. The `pip` package still supports Python >= 3.11
- The CLI, `environment.yml`, `PATH`, `LANG`/`LC_ALL`, `CMD` and `ENTRYPOINT` are unchanged

## v2.100.0 (2026-11-13)

### Feat:

- `job run`, `job clone` and `job resume` accept `--environment-variable NAME=VALUE` to export a Nextflow runtime environment variable before `nextflow run`. The option can be repeated. The only supported variable is `NXF_SYNTAX_PARSER` (`v1` legacy parser, `v2` strict syntax parser), which requires Nextflow 25.04.0 or later
- The Python SDK accepts the same variables with `Job.send_job(..., environment_variable=('NXF_SYNTAX_PARSER=v2',))`, and `Job.clone_or_resume_job(..., environment_variable=...)`
- The CLI and SDK check the variables before submitting and stop with a clear error for an unsupported name, a value other than the allowed ones, a Nextflow version that is too old, a non-Nextflow workflow, a Lifebit Platform Workflow, or Azure/HPC (whose only Nextflow versions are older than 25.04.0). Without `--nextflow-version`, user-imported workflows use 24.04.4, and the error says so
- `job clone` and `job resume` keep the environment variables of the original job; `--environment-variable` replaces the variable with the same name or adds a new one
- `job details` shows the environment variables a job ran with

### Breaking:

- Python 3.11 or later is now required (was 3.9). Python 3.9 is end of life and GitHub's Ubuntu 26.04 runners no longer provide it, so CI now runs on Python 3.11

## v2.99.3 (2026-10-30)

### Fix:

- `interactive-session create` and `resume` volume minimums changed to match the platform: libraries 50 GB, session results 5 GB (was 225 GB), mounted data 5 GB (was 35 GB)
- `--storage` minimum for `interactive-session create` and `resume` lowered from 500 GB to 60 GB (range is now 60-64050 GB). The default stays 500 GB
- Volumes now have maximums: libraries 1000 GB, session results 32000 GB, mounted data 32000 GB. When the even split would take a volume over its maximum, it gets its maximum and the excess goes to the other volumes that weren't set; if they can't hold it, the CLI stops with an error. Likewise, a volume that would fall below its minimum gets its minimum and the difference comes from the other volumes that weren't set, so `--storage 100 --data-volume 10` gives 50 / 40 / 10 GB instead of an error
- `interactive-session resume --storage` can't be smaller than the session's current storage, and no volume (libraries, session results, mounted data) can be smaller than it is now, as it may contain data. The CLI checks the current sizes before calling the API and stops with an error if any would shrink
- `interactive-session resume --storage` now starts the volume split from the session's current volume sizes instead of the `create` default. With only `--storage`, libraries keeps its size and the extra storage is shared evenly by session results and mounted data; volumes that aren't set keep their size plus a share of the rest
- `interactive-session resume` keeps a volume that is already above its maximum (sessions created before the maximums existed) at its current size instead of failing or shrinking it

## v2.99.2 (2026-10-28)

### Fix:

- Log files in `~/.cloudos/logs` no longer contain the API key or Cromwell token: `apikey`, `cromwell_token` and any parameter whose name contains `token`, `secret`, `password` or `key` is written as `***`, in the logged parameters and the logged command line. Their values are also masked wherever they appear in a logged error message or traceback
- Inside free-form values such as `--parameter` and `--command`, secret-named `name=value` assignments, secret options (`--apikey X`, `-k X`, `-t X`), `Bearer`/`Basic` credentials and URL passwords (`scheme://user:X@host`) are masked too. Masking free-form values is best effort: other secrets embedded in them are not detected
- On Linux and macOS, the `~/.cloudos/logs` directory is restricted to mode 0700 and log files to mode 0600, so other local users can't read them. This runs on every command, and also tightens log files written by earlier versions

## v2.99.1 (2026-10-28)

### Fix:

- Docker image: `msgpack` raised to 1.2.3 (`msgpack-python>=1.2.3` in environment.yml) to fix CVE-2026-114613
- A release blocked by the Trivy scan now starts the Security autofix workflow, which opens a fix PR, or re-runs the release when the image already builds clean

## v2.99.0 (2026-10-27)

### Feat:

- `bash job` supports `--custom-script-path` and `--custom-script-project` to run a File Explorer script instead of `--command`
- `bash job` `--parameter` help now documents File Explorer file paths, matching `bash array-job`

### Fix:

- `bash array-job` raises a clear error when the `--custom-script-path` file is not found

## v2.98.1 (2026-10-26)

### Fix:

- Docker image: `urllib3` raised to 2.8.0 to fix CVE-2026-97687, CVE-2026-97689, and `Brotli` to 1.2.1 to fix GHSA-9v8h-qqgm-4m35

## v2.98.0 (2026-10-15)

### Feat:

- `interactive-session create` now sends a `volumeSizes` split (`libraries`, `sessionResults`, `mountedData`) with the session storage for all backends. By default libraries gets 50 GB and the rest is split evenly, so the default 500 GB gives 50 / 225 / 225 GB
- New `--libraries-volume`, `--results-volume` and `--data-volume` options for `interactive-session create` and `resume` set the volumes explicitly. Volumes that aren't set share the rest of `--storage` evenly, and when all three are set `--storage` defaults to their sum
- The volume split is checked before any API call (minimums: libraries 50 GB, session results 225 GB, mounted data 35 GB; volumes must add up to `--storage`)
- `interactive-session create` and `status` show each volume (libraries, session results, mounted data) as its own row under Storage, and `status --output-format csv` adds a column for each volume
- `--storage` range for `interactive-session create` and `resume` changed from 100-5000 GB to 500-64050 GB
- Default Azure instance type for `interactive-session create` changed from `Standard_F1s` to `Standard_D4s_v3`

## v2.97.0 (2026-10-15)

### Feat:

- `interactive-session create` supports `--session-type windows` and `--session-type linux` (AWS only)


## v2.96.1 (2026-09-17)

### Fix:

- Bash job and Bash array job `--parameter` values now resolve File Explorer paths without filename extensions as file references instead of literal text (HSM-8316)
- Nested `Data/` paths now correctly use the current project instead of treating `Data` as a project name

## v2.96.0 (2026-09-09)

### Feat:

- Changed dockerfile and release.yml to address harbor issues
- The release workflow asks the registry, not git, whether a version image is already published, and creates the Git tag after the immutable artefacts (version image tag, PyPI) and before the mutable one (`:latest`)
- CI unit tests now also run on Python 3.14, the version shipped by the container's base image
- Adds a `.dockerignore`, keeping `.git` (and its full history), `tests/`, `docs/` and build artefacts out of the published image
- The image cleanup now also removes the `conda_rattler_solver` plugin and the `conda-meta` entries for the rattler packages, so the scanner's inventory matches what is actually installed

## v2.95.1 (2026-08-20)

### Fix:

- `--job-config` parse errors now report the line number and the offending line, instead of only naming the file
- `--job-config` no longer absorbs an end-of-line comment into a parameter value, which silently sent values such as `0.5//colocwindowsizeinMBp`
- `--job-config` gives a specific error for a value spanning several lines, pointing to `--params-file` for structured values
- `--job-config` no longer silently drops parameters whose name contains `params`, such as `input_params` or `extra_params_file`
- `--job-config` raises an error for a parameter with no value, instead of sending an empty one to the pipeline
- `--job-config` reports a file with no `params { ... }` block, and names the unsupported `params.name = value` form, instead of failing with `did not contain any valid parameter`
- `--job-config` reports a `params` block opened and closed on the same line, instead of silently parsing no parameters
- `--job-config` warns when a value looks like a list, showing the element count and the exact string the pipeline will receive, since `[ ]` is not expanded into a Nextflow list
- `--job-config` skips block comment continuation lines (`*`, `*/`) instead of failing on them
- Documents that `--job-config` takes only flat `name = value` parameters and is not a `nextflow.config` file

## v2.95.0 (2026-06-30)

### Breaking:

- Removes the `cloudos datasets link` command. Linking files and folders to an interactive analysis is now done through `cloudos interactive-session link` or the `--link` option of `cloudos interactive-session create`

## v2.94.1 (2026-06-29)

### Patch:

- Add correct import for `cloudos interactive-session link` command in docs building

## v2.94.0 (2026-06-23)

### Feat:

- Adds `cloudos queue create` with preset templates (e.g. `standard-stable`, `standard-gpu`)
- Adds `--set-default` to mark a new queue as the workspace default

## v2.93.1 (2026-06-12)

### Fix:

- Removes app sessions from the listing of interactive sessions

## v2.93.0 (2026-05-28)

### Feat:

- Moves `cloudos link` into the `interactive-session` module as `cloudos interactive-session link`
- File Explorer paths now infer the project name from the first path segment (e.g. `my-project/Data/folder`); standard top-level folder names (`Data`, `AnalysesResults`, `Analyses_Results`, `Analyses-Results`, `Cohorts`) are treated as relative to the profile project
- Removes `--mount` from `cloudos interactive-session create`
- Introduces `--copy` as an optional flag of `--link` in `cloudos interactive-session create` to copy data into the session

## v2.92.0 (2026-06-23)

### Feat

- Add support for procurement images set/reset for azure provider
- Consolidate the image type to regular sessions

## v2.91.0 (2026-05-28)

### Feat

- Implements linking of files in interactive session creation
- Implements linking of files in `cloudos link`
- Removes support for linking while resuming a paused interactive session

## v2.90.2 (2026-05-07)

### Patch

- Fixes Dockerfile to correct a Release automation issue. No changes to the actual package code

## v2.90.1 (2026-05-06)

### Patch

- Fixes `--array-parameter` for multiple occurrences

## v2.90.0 (2026-04-29)

### Feat

- Adds linking of multiple Lifebit Platform File Explorer folders or S3 paths at once. Can be used with command `cloudos link` or `cloudos interactive-session create --link`

## v2.89.2 (2026-04-22)

### Patch

- Updated all user-facing references from "CloudOS" to "Lifebit Platform" in README and CLI help messages
- Technical identifiers (command names, package names, URLs) remain unchanged for backward compatibility

## v2.89.1 (2026-04-17)

### Patch

- Fixes job list table to be more dynamically responsive.

## v2.89.0 (2026-04-16)

### Feat

- Removes support for lustre file system

## v2.88.2 (2026-04-15)

### Patch

- Fixes job resume for bool parameters. If the user has something like `--my_param true`, now it
  is correctly passed as string and not as a bool (the platform only accepts strings for user params).

## v2.88.1 (2026-04-14)

### Patch

- Add default time limit for Interactive Analysis

## v2.88.0 (2026-04-03)

### Feat

- Adds support for nextflow versions '25.04.8' and '25.10.4'
- Updates nextflow versions defaults for user imported pipelines and lifebit-owned pipelines

## v2.87.1 (2026-03-30)

### Fix

- fix for when api returns initializing instead of initialising

## v2.87.0 (2026-03-30)

### Feat

- Adds system queues

## v2.86.0 (2026-03-23)

### Feat

- Adds resuming of an interactive session

## v2.85.0 (2026-03-20)

### Feat

- Adds pausing of an interactive session

## v2.84.0 (2026-03-19)

### Feat

- Adds interactive session status

## v2.83.0 (2026-03-18)

### Feat

- Adds interactive session class
- Adds interactive session listing
- Adds interactive session creation

## v2.82.1 (2026-03-11)

### Patch

- Fixes `--filter-queue` to retrieve jobs even if the initial page has none matching the filters

## v2.82.0 (2026-03-10)

### Feat

- Adds rich table output for `workflow/queue/project list` subcommand

## v2.81.2 (2026-03-04)

### Patch

- Adds `--image-version` option for `procurement set` subcommand

## v2.81.1 (2026-02-24)

### Patch

- Adds Azure Blob support for `job run --params-file` using `az://<account>.blob.core.windows.net/<container>/<blob>`
- Updates `--params-file` docs/help and parsing validation behavior for Azure payload generation
- Updates `--filter-queue` after API changes

## v2.81.0 (2026-02-19)

### Feat

- Adds CIs for DEV and Azure

## v2.80.0 (2026-02-16)

### Feat

- Adds new parameter `--params-file` for `job run` that supports .json/.yaml/.yml extensions

## v2.79.0 (2026-01-28)

### Patch

- Refactor `__main__.py` to move commands into separate files for better organization
- Improve CI/CD pipeline to test additional functionalities and use dynamically generated job IDs from tests instead of predefined values

## v2.78.0 (2026-01-13)

### Feat

- Adds force abort

## v2.77.0 (2025-12-18)

### Feat

- Adds job archive
- Adds job unarchive

## v2.76.4 (2025-01-05)

### Patch

- Fix `job details` for failed jobs that has no start and end time properties

## v2.76.3 (2026-01-02)

### Patch

- Add `--project-name` as required for `datasets` subcommands `ls`

## v2.76.2 (2025-12-17)

### Patch

- Fix code revision when resuming jobs

## v2.76.1 (2025-12-10)

### Heal

- improves docs

## v2.76.0 (2025-12-05)

### Feat

- Adds new link command

## v2.75.1 (2025-12-05)

### Patch

- Removes semi-colon ':' from error messages

## v2.75.0 (2025-12-03)

### Feat

- adds tablular standard output for job list

## v2.74.0 (2025-12-05)

### Feat

- Adds bulk deletion script with documentation

## v2.73.0 (2025-12-02)

### Feat

- Adds CSV output format for `datasets ls` with or without `--details`
- Adds PR template

## v2.72.0 (2025-12-02)

### Feat

- Adds clickable link to job details

## v2.71.0 (2025-11-26)

### Feat

- Adds job workdir --delete [--yes] to delete "intermediate" job results. Delete functionality needs to be enabled in the workspace

## v2.70.1 (2025-11-11)

### Patch

- Add workspace_id to abort command through `get_job_status()`

## v2.70.0 (2025-11-17)

### Feat

- Adds job results --delete [--yes] to delete "final" job results. Delete functionality needs to be enabled in the workspace

## v2.69.1 (2025-11-18)

### Feat

- Patches import workflow for an edge case when the repo name ends with "g", "i" or "t"

## v2.69.0 (2025-11-12)

### Feat

- Adds (deletion) status check for job results
- Adds (deletion) status check for job workdir
- Adds error message for when trying to get workdirs or results that have been deleted

## v2.68.0 (2025-11-07)

### Feat

- Adds checks for linking job completion
- Fix workdir command to return correct path for resumed jobs.

## v2.67.0 (2025-11-06)

### Feat

- Implement viewing related job analyses

## v2.66.2 (2025-11-5)

### Patch

- Fix job help message for resume and clone
- Implements datasets ls for single files

## v2.66.1 (2025-10-29)

### Patch

- Fix version tagging for the release in quay

## v2.66.0 (2025-10-22)

### Feat

- Automates release process

## v2.65.1 (2025-10-22)

### Patch

- For `job run`, allow sending the job without nextflow profile, parameter, job config as in the UI

## v2.65.0 (2025-10-17)

### Feat

- Improve `configure` command implementation by removing duplicated code and logic
- Backwards compatible and easier to maintain

## v2.64.2 (2025-10-14)

### Patch

- For job details, make sure when None is present add "Not specified"

## v2.64.1 (2025-10-10)

### Patch

- Adds workspace_id as `teamId` to get_job_status() endpoint request. This enables performing `cloudos job details/workdirs/logs/results/abort/status` on other users from the workspace

## v2.64.0 (2025-10-06)

### Feat

- Adds `--link` flag to `workdir`, `results` and `logs` commands

## v2.63.0 (2025-10-03)

### Feat

- Adds more info in the Type column of the `ls --details` table

## v2.62.1 (2025-10-07)

### Patch

- Fixes a wrongly passed parameters to the folder creation during datasets copy requests

## v2.62.0 (2025-10-02)

### Feat

- Adds job cost details in stdout, csv and json formats

## v2.61.2 (2025-09-25)

### Patch

- Adds accelerate saving results option for bash job and array-job

## v2.61.1 (2025-09-25)

### Patch

- Fixes logging

## v2.61.0 (2025-09-24)

### Feat

- Adds accelerate saving results option

## v2.60.5 (2025-09-22)

### Patch

- Fix how bash job and bash array-job run without a mandatory --parameter
- Fix --debug to appear in all commands and subcommands
- Fix different error formats, by using a single format

## v2.60.4 (2025-09-19)

### Patch

- Updates job details output name and adds missing csv format
- Updates page, page-size and last-n-jobs for job-list

## v2.60.3 (2025-09-18)

### Patch

- Fixes job resume, only works for completed, aborted or failed job status

## v2.60.2 (2025-09-09)

### Patch

- Fixes workdir fetching from resumable jobs

## v2.60.1 (2025-09-09)

### Patch

- Fixes clone and resume bugs

## v2.60.0 (2025-09-50)

### Feat

- Adds sphinx docs

## v2.59.0 (2025-09-05)

### Feat

- Implements error logging

## v2.58.1 (2025-09-04)

### Patch

- Change error message when copying files to s3 folder
- Change error message when removing user-uploaded files
- Raises error message if no session-id is provided to datasets link
- Added some error messages for job workdir

## v2.58.0 (2025-09-01)

### Feat

- Adds job owner filtering

## v2.57.0 (2025-08-29)

### Feat

- Improves documentation

## v2.56.0 (2025-08-18)

### Feat

- Adds support for querying the working directory of a job.

## v2.55.0 (2025-08-27)

### Feat

- changes column name in datasets ls --details command from "File Name" to "Virtual Name".
- Improved error message when attempting to move an item to an S3 folder
- Changed terminology in messages in datasets rm
- Added validation to ensure only folders can be linked and improves error message

## v2.54.0 (2025-08-29)

### Feat

- Adds support for resuming jobs

## v2.53.0 (2025-08-25)

### Feat

- Adds support for job cloning with 'cloudos job clone' command
- Enables cloning existing jobs with parameter overrides including queue-name, cost-limit, master-instance, job-name, nextflow-version, branch, nextflow-profile, save-logs, use-fusion, workflow-name, and parameter
- Provides comprehensive parameter validation and error handling for job cloning operations

## v2.52.0 (2025-08-25)

### Feat

- Implements filtering options for `cloudos job list` (`filter_status`, `filter_job_name`, `filter_project`, `filter_workflow`, `filter_job_id`, `filter_only_mine` , `filter_owner`, `filter_queue` )

## v2.51.0 (2025-08-21)

### Fix

- set image name

## v2.50.0 (2025-08-14)

### Feat

- Improves error messages for api-related errors
- removes the traceback to make the error more user-friendly
- adds a --debug flag to allow users/developers to get the traceback

## v2.49.0 (2025-08-07)

### Feat

- Enhanced CSV export functionality for job lists with improved column naming, ordering, and data formatting

## v2.48.0 (2025-08-06)

### Feat

- Adds support for creating new projects with 'cloudos project create' command

## v2.47.1 (2025-07-30)

### Fix

- Patches procurement_id requirement error in all commands

## v2.47.0 (2025-07-29)

### Feat

- Adds support for set and reset organisation images associated with a given procurement.

## v2.46.0 (2025-07-28)

### Feat

- Adds support for listing organisation images associated with a given procurement.

## v2.45.0 (2025-07-18)

### Feat

- Implements `--last` flag to use the last imported workflow in case of duplication

## v2.44.0 (2025-07-17)

### Feat

- Implements searching the API for workflow name

## v2.43.0 (2025-07-17)

### Feat

- Implements searching the API for project name to get project id

## v2.42.0 (2025-07-17)

### Feat

- Link File Explorer folder to Interactive Analysis

## v2.41.0 (2025-07-14)

### Feat

- Adds azure support for `datasets cp`

## v2.40.0 (2025-07-11)

### Feat

- Adds azure support for `datasets ls --details`

## v2.39.0 (2025-07-14)

### Feat

- Adds azure support for `datasets ls`

## v2.38.3 (2025-07-08)

### Fix

- Array file project

## v2.38.2 (2025-07-07)

### Fix

- Adds error message for `cp` `mv` and `rm` for forbidden operations on s3folders and files

## v2.38.1 (2025-07-04)

### Fix

- Set `--workflow-name` as required in `cloudos workflow import` to trigger the correct error message

## v2.38.0 (2025-07-03)

### Feat

- Links S3 folder to Interactive Analysis (`cloudos datasets link`)

## v2.37.1 (2025-07-01)

### Fix

- Change error messaging for missing parameters that could be configured in profiles

## v2.37.0 (2025-06-30)

### Feat

- Allows **specifying** different projects for parameter options i.e. `-p --file1=PROJECT1/Data/input.csv -p --file2=Project2/Data/input.csv`

## v2.36.0 (2025-06-27)

### Feat

- Adds command to remove files.
- Adds ci tests for cp and mkdir
- Patch s3 folders listing files

## v2.35.0 (2025-06-27)

### Feat

- Adds command to create new folders

## v2.34.0 (2025-06-25)

### Feat

- Adds command to copy files and folders within and across projects within the same workspace.

## v2.33.0 (2025-06-25)

### Feat

- Send bash array-jobs to the platform
- Retrieve columns from bash array files using the API

## v2.32.1 (2025-06-25)

### Patch

- Fixes how data items and glob patterns are identified in job details.

## v2.32.0 (2025-06-17)

### Feat

- Adds command to rename files.

## v2.31.1 (2025-06-17)

### Patch

- Make repository platform consistent in configuration

## v2.31.0 (2025-06-17)

### Feat

- Adds command to show the path to logs and results of jobs

## v2.30.0 (2025-06-16)

### Feat

- Unify all workflow import platforms into a single child class

## v2.29.0 (2025-06-13)

### Feat

- Adds command to move files within and across project within the same workspace.

## v2.28.0 (2025-06-11)

### Feat

- Adds new subcommand `details` for `job`, to retrieve and view job details either in stdout or json

## v2.27.0 (2025-06-10)

### Feat

- Adds command to list details of files `cloudos datasets ls <path> --profile <profile> --details`

## v2.26.1 (2025-06-10)

### Patch

- Fix PyPi build

## v2.26.0 (2025-06-05)

- Adds datasets class
- Adds command to list files `cloudos datasets ls <path> --profile <profile>`

## v2.25.0 (2025-05-30)

### Feat

- Adds the ability to import workflows from Gitlab and Github

## v2.24.0 (2025-05-29)

### Feat

- Adds `--azure-worker-instance-type` to `cloudos job run` command, to be able to specify the worker node instance type to be used in azure
- Adds `--azure-worker-instance-disk` to `cloudos job run` command, to be able to specify the disk size in GB for the worker node to be used in azure
- Adds `--azure-worker-instance-spot` to `cloudos job run` command, to be able to specify whether the azure worker nodes have to be spot instances or not

## v2.23.0 (2025-05-26)

- Updates jobs POST endpoint from v1 to v2
- Removes `cloudos job run-curated-examples` functionality, as it was deprecated from the platform
- Removes the following deprecated `cloudos job run` flags: `spot`, `ignite`, `batch`
- Adds `--git-branch` to `cloudos job run` command, to be able to specify the git branch to run

## v2.22.0 (2025-05-15)

### Feat

- Adds ability to send bash jobs in sequential sample processing (only strings)
- Updates requirements

## v2.21.0 (2025-05-13)

### Feat

- Adds ability to configure profiles for all commands

## v2.20.0 (2025-04-25)

### Feat

- Adds ability to abort jobs (single or multiple)

## v2.19.1 (2025-04-14)

### Fix

- Jobs URL fix for pointing to updated path

## v2.19.0 (2025-03-27)

### Feature

- Update Nextflow version dependencies for aws, azure and hpc environments
- Adds [rich_click](https://github.com/ewels/rich-click) to improve help output text

## v2.18.0 (2025-03-05)

### Feature

- Updates GET projects endpoint to v2.

## v2.17.0 (2025-02-20)

### Feature

- Adapts the repository to be uploaded to PyPI. The adaptation required the change of the module name, from `cloudos` to `clouods_cli`.

## v2.16.0 (2025-01-21)

### Feature

- Adds the new parameter `--use_private_docker_repository` to launch jobs using private docker images from a linked docker.io account.

## v2.15.0 (2025-01-16)

### Feature

- Updates GET workflows endpoint to v3.

## v2.14.0 (2024-12-18)

- Adds the new `--accelerate-file-staging` parameter to job submission to add support for AWS S3 mountpoint for quicker file staging.

## v2.13.0 (2024-12-03)

### Feature

- Adds new `--archived` flag to `cloudos job list` to allow getting archived jobs list.

### Patch

- Updates GET job list to use API v2 endpoint.

## v2.12.0 (2024-11-27)

### Feature

- Adds the new parameter `--nextflow-version` to select the Nextflow version for job submissions.
- Now `--cloudos-url` can also take URLs with a trailing `/`

## v2.11.2 (2024-11-6)

### Fix

- Updates API requests to only use API key via HTTP header. Done in preparation for the upcoming deprecation of API key via parameters in CloudOS API.

## v2.11.1 (2024-10-22)

### Fix

- Updates queue support to disallow queue selection on fixed-queue workflows.

## v2.11.0 (2024-04-16)

- Now, the default `cloudos job run` command will save job process logs. To prevent saving process logs, you can use the new flag `--do-not-save-logs`.
- Removes unsupported `--spot` option from `cloudos job run`.

## v2.10.0 (2024-04-11)

- Adds the new parameter `--workflow-docs-link` to add a documentation link to the imported workflow.

## v2.9.0 (2024-04-09)

- Adds `workflow import` command, allowing user to import Nextflow workflows to CloudOS.

## v2.8.0 (2024-04-05)

- Adds support for using CloudOS HPC executor.

## v2.7.0 (2024-03-21)

### Feature

- Changes the default Nextflow executor to be AWSbatch. Now, the `--batch` flag is no longer necessary (although it's maintained for backwards compatibility) and a new `--ignite` flag is created to support ignite if available.
- Selects the CloudOS workspace default queue, when no valid `--job-queue` is provided.

## v2.6.3 (2024-03-19)

### Fix

- Discards archived worflows from the executable ones, as they will always produce an error.

## v2.6.2 (2024-01-12)

### Fix

- Adds an error strategy to retry GET/POST requests on time-out errors.

## v2.6.1 (2023-10-11)

### Fix

- Improve parsing of parameters added with `-p`. Now they can include internal `=` symbols.

## v2.6.0 (2023-06-22)

### Feature

- adds Azure support

## v2.5.0 (2023-05-02)

### Feature

- adds job queue support to batch runs

## v2.4.0 (2023-04-28)

### Feature

- add queue list command

## v2.3.0 (2023-04-26)

### Feature

- add run-curated-examples command

## v2.2.0 (2023-04-19)

### Documentation

- add commitizen support

### Feature

- add project list
- add workflows list --curated option

### 2.1.0 - 2023-03-30

- Feature: `cloudos job list` has the new parameter `--last-n-jobs n`, if used, the last
  `n` jobs from the user will be collected. Default is last 30, which was the previous behaviour.

### 2.0.1 - 2023-03-07

- Removes some default fields returned from `cloudos job list` command in preparation for
  its deprecation from the CloudOS API. In particular, the following fields were removed:
  _ `resumeWorkDir`
  _ `project.user` \* `project.team`

### 2.0.0 - 2023-02-20

- Remove all cohort browser functionality that will be maintained in a separated
  repository.

### 1.3.2 - 2023-02-08

- Patch: fixes problems with CloudOS environments using the new API specification for
  `projects` endpoint while maintaining backwards compatibility.

### 1.3.1 - 2022-12-01

- Patch: fixes `BarRequestException` and `TimeOutException` messages when the response from
  the API server is empty.

### 1.3.0 - 2022-11-07

- All Cromwell functionality works now with personal API key. The
  `--cromwell-token` argument is maintained for backwards compatibility, but can
  be completely substituted by `--apikey`.
- Changes `--wdl-importsfile` parameter to be optional even when running a
  WDL pipeline as `importsFiles` are not always present in WDL pipelines.
- Fixes some incomplete error messages.

### 1.2.1 - 2022-11-03

- Modifies default `--cost-limit` from infinite (`-1`) to `30.0`. This will prevent
  wasting resources without a purpose of running a pipeline.

### 1.2.0 - 2022-10-28

- Adds `--disable-ssl-verification` new flag to be able to disable SSL certificate
  verification when required. It also disables `urllib3` associated warning messages.
- Adds `--ssl-cert` new option to specify the path to the corresponding SSL certificate
  file.

### 1.1.0 - 2022-09-29

- Adds `--request-interval` new parameter to allow the custom time specification
  for job status request. This will be useful for big jobs, to specify a bigger
  interval since a smaller one is causing the API to consider it as spam or simply
  to crash.
- Changes `REQUEST_INTERVAL` for `REQUEST_INTERVAL_CROMWELL`. This is only used in the
  `cromwell` workflows.

### 1.0.0 - 2022-07-28

- Adds `--parameter / -p` new argument to allow to specify the job
  parameters using the command-line.
  This version introduces a backwards incompatible change
  The -p flag is now used for parameters and not for the nextflow profile.
  Commands that utilised -p for denoting a profile will break with this release.

### 0.1.4 - 2022-07-27

- Unittests added for method `load` and `create` from class `Cloudos`

### 0.1.3 - 2022-07-26

- Adds `--cost-limit <float>` to `cloudos job run` command. It is
  used to indicate the job cost limit, in $.

### 0.1.2b - 2022-07-26

- Adds worked example of CohortBrowser to README

### 0.1.2 - 2022-07-14

- Adds WDL pipeline support, iteration 2: WDL workflows can be run
  using the regular `cloudos job run` using the new arguments:
  _ `--wdl-mainfile`
  _ `--wdl-importsfile` \* `--cromwell-token`
- Adds the new argument `--repository-platform` to specify the
  repository platform (Default: 'github').

### 0.1.1 - 2022-07-12

- Adds WDL pipeline support, iteration 1: cromwell server managing.
  Now, a new command `cloudos cromwell` is available, with the following
  subcommands:
  _ status
  _ start \* stop

### 0.1.0 - 2022-07-07

- Adds `cloudos workflow list` command. This command allows to
  collect all the workflows data from a given workspace.
- Adds JSON output for `cloudos job list` and `cloudos workflow list`
  commands.

### 0.0.9 - 2022-06-28

- Adds support for lustre storage with the new `--storage-mode` and
  `--lustre-size` parameters.

### 0.0.8 - 2022-06-16

- Adds `--nextflow-profile` parameter to accept nextflow profiles. It
  also makes `--job-config` parameter optional, as a run with only
  profiles is possible.

### 0.0.7a - 2022-04-07

- Hotfix: extends the wait time from 1s to 60s when checking for job
  status (`--wait-completion true`). This helps preventing API call
  errors from CloudOS API server.

### 0.0.7 - 2021-03-10

- Adds support for aborted jobs
- Adds `--batch` option to `job` subtool to be able to use `batch`
  executor instead of the default `ignite` in CloudOS.

### 0.0.6 - 2021-12-09

- Unittests added for method `process_job_list` from class `Cloudos`
- Unittests added for method `convert_nextflow_to_json` from class `Jobs`

### 0.0.5b - 2021-11-24

- Adds Cohort class

### 0.0.5 - 2021-11-16

- Adds `git-commit` and `--git-tag` optional arguments to
  `cloudos job run` to be able to set the github commit or tag
  to run.

### 0.0.4 - 2021-10-15

- Changes `--job-params` to `--job-config`
- Removes the collection of the `project.description` column from the
  returned json when listing all jobs, as this column is not available
  in all the CloudOS workspaces.

### 0.0.3 - 2021-09-08

- Adds `cloudos job list` command.
- Minor changes in `stdout` of the other commands to improve
  readability.
- Adds a small docstring to each command.

### 0.0.2 - 2021-09-07

- Refactors `runjob` and `jobstatus` commands. Now, the main
  `cloudos` tool have the `job` subtool which in turn has its
  `run` and `status` commands performing the previous
  functionality. This way, now the tool can be used with:
  `cloudos job run [OPTIONS]` and `cloudos job status [OPTIONS]`.
- Adding `--wait-completion` option to `cloudos job run` command,
  to be able to wait until job completion or failure.

### 0.0.1 - 2021-08-18

Initial implementation of the `cloudos` python package:

- Implements `runjob` and `jobstatus` commands to send jobs and get
  - Minor changes in `stdout` of the other commands to improve
readability.
- Adds a small docstring to each command.

### 0.0.2 - 2021-09-07

- Refactors `runjob` and `jobstatus` commands. Now, the main
`cloudos` tool have the `job` subtool which in turn has its
`run` and `status` commands performing the previous
functionality. This way, now the tool can be used with:
`cloudos job run [OPTIONS]` and `cloudos job status [OPTIONS]`.
- Adding `--wait-completion` option to `cloudos job run` command,
to be able to wait until job completion or failure.

### 0.0.1 - 2021-08-18

Initial implementation of the `cloudos` python package:

- Implements `runjob` and `jobstatus` commands to send jobs and get
their status, respectively.
