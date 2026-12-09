"""Nextflow version resolution and validation utilities.

The Nextflow versions supported on each execution platform, and the runtime
environment variables each version accepts, are fetched from Lifebit Platform
(GET /api/v1/jobs/nextflow/versions). The lists in cloudos_cli.constants are only
used when that request fails.
"""

import logging
import re
from collections.abc import Mapping
from dataclasses import dataclass, field

import requests
import rich_click as click

from cloudos_cli.clos import Cloudos
from cloudos_cli.constants import (
    AWS_NEXTFLOW_VERSIONS,
    AZURE_NEXTFLOW_VERSIONS,
    HPC_NEXTFLOW_VERSIONS,
    AZURE_NEXTFLOW_LATEST,
    HPC_NEXTFLOW_LATEST,
    NEXTFLOW_ENVIRONMENT_VARIABLES,
    NEXTFLOW_LATEST,
    PLATFORM_WORKFLOW_NEXTFLOW_VERSION,
    USER_WORKFLOW_NEXTFLOW_VERSION
)
from cloudos_cli.utils.errors import BadRequestException

logger = logging.getLogger(__name__)

# Allowed values of an environment variable; None means any value is accepted
AllowedValues = tuple[str, ...] | None
UNPARSABLE_VERSION = (-1, -1, -1)

BOOLEAN_VALUES = ('true', 'false')
BUILT_IN_NEXTFLOW_VERSIONS = {
    'aws': (AWS_NEXTFLOW_VERSIONS, PLATFORM_WORKFLOW_NEXTFLOW_VERSION),
    'azure': (AZURE_NEXTFLOW_VERSIONS, AZURE_NEXTFLOW_LATEST),
    'hpc': (HPC_NEXTFLOW_VERSIONS, HPC_NEXTFLOW_LATEST)
}
# Platforms with a single Nextflow version, and their display names
FIXED_VERSION_PLATFORMS = {'azure': 'Azure', 'hpc': 'HPC'}
# Versions that still support DSL1: the others get a DSL2-only warning
DSL1_NEXTFLOW_VERSIONS = (PLATFORM_WORKFLOW_NEXTFLOW_VERSION, AZURE_NEXTFLOW_LATEST)


def version_tuple(version: str | None) -> tuple[int, int, int] | None:
    """Return (major, minor, patch) for a Nextflow version string.

    Suffixes such as '-edge' are ignored, so '22.11.1-edge' is (22, 11, 1).

    Parameters:
    -----------
    version: string
        A Nextflow version, e.g. '25.10.4'.

    Returns:
    --------
        The version as a tuple of ints, or None if it can't be parsed.
    """
    match = re.match(r'^(\d+)\.(\d+)\.(\d+)', str(version))
    if match is None:
        return None
    major, minor, patch = (int(part) for part in match.groups())
    return major, minor, patch


def is_version_at_least(version: str | None, min_version: str) -> bool:
    """Return True if `version` is `min_version` or later (False if unparsable)."""
    parsed = version_tuple(version)
    return parsed is not None and parsed >= version_tuple(min_version)


@dataclass(frozen=True)
class NextflowVersionInfo:
    """A Nextflow version and the runtime environment variables it accepts.

    `environment_variables` maps each accepted variable name to its allowed values
    (None when any value is accepted).
    """

    version: str
    environment_variables: Mapping[str, AllowedValues] = field(default_factory=dict)


@dataclass(frozen=True)
class NextflowVersions:
    """The Nextflow versions supported on an execution platform."""

    execution_platform: str
    versions: tuple[NextflowVersionInfo, ...]
    default_version: str | None = None
    from_api: bool = False

    @property
    def names(self) -> list[str]:
        """The supported version strings, in the order the API returned them."""
        return [info.version for info in self.versions]

    @property
    def latest(self) -> str:
        """The highest supported version (unparsable versions sort first)."""
        return max(self.names,
                   key=lambda version: version_tuple(version) or UNPARSABLE_VERSION)

    def get(self, version: str | None) -> NextflowVersionInfo | None:
        """Return the information of `version`, or None if it isn't supported."""
        return next((info for info in self.versions if info.version == version), None)


def _built_in_environment_variables(version: str) -> dict[str, AllowedValues]:
    return {
        name: tuple(definition['allowed_values'])
        for name, definition in NEXTFLOW_ENVIRONMENT_VARIABLES.items()
        if is_version_at_least(version, definition['min_nextflow_version'])
    }


def built_in_nextflow_versions(execution_platform: str) -> NextflowVersions:
    """Return the Nextflow versions built into the CLI for an execution platform.

    Used when the API can't be reached. Unknown platforms get the AWS versions.

    Parameters:
    -----------
    execution_platform: string
        The execution platform: 'aws', 'azure' or 'hpc'.

    Returns:
    --------
        The built-in versions, with the built-in environment variable allowlist.
    """
    versions, default_version = BUILT_IN_NEXTFLOW_VERSIONS.get(
        execution_platform, BUILT_IN_NEXTFLOW_VERSIONS['aws'])
    infos = tuple(NextflowVersionInfo(version, _built_in_environment_variables(version))
                  for version in versions)
    return NextflowVersions(execution_platform, infos, default_version, from_api=False)


def _parse_allowed_values(definition: dict) -> AllowedValues:
    if definition.get('type') == 'boolean':
        return BOOLEAN_VALUES
    allowed_values = definition.get('allowedValues')
    if allowed_values is None or allowed_values == []:
        return None
    if (not isinstance(allowed_values, list)
            or not all(isinstance(value, str) for value in allowed_values)):
        raise ValueError('invalid allowedValues in the response: '
                         f'{allowed_values!r}')
    return tuple(allowed_values)


def _parse_version_info(item: dict) -> NextflowVersionInfo:
    version = item['version']
    if not isinstance(version, str) or not version:
        raise ValueError(f'invalid Nextflow version in the response: {version!r}')
    definitions = item.get('environmentVariables')
    if definitions is None:
        # Older API without per-version environment variables: built-in allowlist
        return NextflowVersionInfo(version, _built_in_environment_variables(version))
    environment_variables = {definition['name']: _parse_allowed_values(definition)
                             for definition in definitions}
    return NextflowVersionInfo(version, environment_variables)


def parse_nextflow_versions(content: dict, execution_platform: str) -> NextflowVersions:
    """Build NextflowVersions from a GET /api/v1/jobs/nextflow/versions response.

    Parameters:
    -----------
    content: dict
        The response body: {'defaultVersion': ..., 'nextflowVersions': [...]}.
    execution_platform: string
        The execution platform the versions were requested for.

    Returns:
    --------
        The versions supported on the execution platform.

    Raises:
    -------
        ValueError: If the response has no Nextflow versions, or a version,
            its allowedValues or the defaultVersion is invalid.
        KeyError: If a version entry has no 'version'.
    """
    items = content.get('nextflowVersions') if isinstance(content, dict) else None
    if not items:
        raise ValueError('the response has no Nextflow versions')
    infos = tuple(_parse_version_info(item) for item in items)
    default_version = content.get('defaultVersion')
    if default_version is not None and default_version not in [
            info.version for info in infos]:
        raise ValueError('invalid default Nextflow version in the response: '
                         f'{default_version!r}')
    return NextflowVersions(execution_platform, infos, default_version,
                            from_api=True)


def fetch_nextflow_versions(
    cloudos: Cloudos,
    *,
    workspace_id: str,
    execution_platform: str,
    verify: bool | str = True
) -> NextflowVersions:
    """Fetch the Nextflow versions supported on an execution platform.

    They come from Lifebit Platform. When the request fails or the response can't
    be read, a warning is shown and the versions built into the CLI are returned.

    Parameters:
    -----------
    cloudos: Cloudos
        The Lifebit Platform connection (a Job object also works).
    workspace_id: string
        The Lifebit Platform workspace id.
    execution_platform: string
        The execution platform: 'aws', 'azure' or 'hpc'.
    verify: boolean or string
        Whether to use SSL verification, or the path to the SSL certificate file.

    Returns:
    --------
        The supported Nextflow versions.
    """
    try:
        content = cloudos.get_nextflow_versions(workspace_id, execution_platform,
                                                verify=verify)
        return parse_nextflow_versions(content, execution_platform)
    except (BadRequestException, requests.exceptions.RequestException,
            ValueError, KeyError, TypeError) as exc:
        logger.debug('Could not fetch the Nextflow versions', exc_info=exc)
        built_in = built_in_nextflow_versions(execution_platform)
        click.secho(
            'Warning: could not get the supported Nextflow versions from Lifebit '
            f'Platform ({exc}). Using the versions built into the CLI for '
            f'\'{execution_platform}\': {", ".join(built_in.names)}.',
            fg='yellow', bold=True
        )
        return built_in


def _default_nextflow_version(
    execution_platform: str,
    is_module: bool,
    nextflow_versions: NextflowVersions,
    verbose: bool
) -> str:
    if execution_platform in FIXED_VERSION_PLATFORMS:
        # Azure and HPC have a fixed Nextflow version
        version = nextflow_versions.default_version or nextflow_versions.latest
        label = FIXED_VERSION_PLATFORMS[execution_platform]
    elif is_module:
        version, label = PLATFORM_WORKFLOW_NEXTFLOW_VERSION, 'Platform Workflow'
    else:
        version, label = USER_WORKFLOW_NEXTFLOW_VERSION, 'user-imported workflow'
        if nextflow_versions.get(version) is None:
            # Lifebit Platform no longer supports the CLI default
            version = nextflow_versions.default_version or nextflow_versions.latest
    if verbose:
        print(f'\t...Using default Nextflow version {version} for {label}')
    return version


def _platform_workflow_version(nextflow_version: str, execution_platform: str,
                               workflow_name: str | None) -> str:
    fixed_version = (AZURE_NEXTFLOW_LATEST if execution_platform == 'azure'
                     else PLATFORM_WORKFLOW_NEXTFLOW_VERSION)
    if nextflow_version != fixed_version:
        workflow_msg = f' \'{workflow_name}\'' if workflow_name else ''
        on_azure = ' on Azure' if execution_platform == 'azure' else ''
        click.secho(
            f'The selected workflow{workflow_msg} is a Lifebit Platform Workflow. '
            f'Platform Workflows{on_azure} only work with Nextflow version '
            f'{fixed_version}, so {nextflow_version} can\'t be used. '
            f'Switching to use {fixed_version}',
            fg='yellow', bold=True
        )
    return fixed_version


def _validate_for_platform(nextflow_version: str, execution_platform: str,
                           nextflow_versions: NextflowVersions) -> str:
    if nextflow_versions.get(nextflow_version) is not None:
        return nextflow_version
    available_versions = ', '.join(nextflow_versions.names)
    if execution_platform == 'azure':
        fallback = nextflow_versions.default_version or nextflow_versions.latest
        click.secho(
            f'Warning: Nextflow version \'{nextflow_version}\' is not supported for '
            f'Azure execution platform. Azure only supports: {available_versions}. '
            f'Switching to use {fallback}.',
            fg='yellow', bold=True
        )
        return fallback
    raise click.BadParameter(
        f'Unsupported Nextflow version \'{nextflow_version}\' for '
        f'{execution_platform.upper()} execution platform. Supported versions are: '
        f'{available_versions}, or \'{NEXTFLOW_LATEST}\'.'
    )


def resolve_nextflow_version(
    nextflow_version: str | None,
    execution_platform: str,
    is_module: bool,
    workflow_name: str | None = None,
    verbose: bool = False,
    nextflow_versions: NextflowVersions | None = None
) -> str:
    """Resolve and validate the Nextflow version for a job submission.

    Sets the default for the platform and workflow type, resolves 'latest' to the
    highest supported version, forces the fixed version of Platform Workflows and
    checks the version is supported on the execution platform.

    Parameters:
    -----------
    nextflow_version: string
        The requested Nextflow version, 'latest', or None for the default.
    execution_platform: string
        The execution platform: 'aws', 'azure' or 'hpc'.
    is_module: boolean
        Whether the workflow is a Lifebit Platform Workflow (module).
    workflow_name: string
        The workflow name, for informative messages.
    verbose: boolean
        Whether to print verbose messages.
    nextflow_versions: NextflowVersions
        The supported versions, as returned by fetch_nextflow_versions. When None, the
        versions built into the CLI are used.

    Returns:
    --------
        The resolved and validated Nextflow version.

    Raises:
    -------
        click.BadParameter: If the version isn't supported on AWS or HPC.
    """
    if nextflow_versions is None:
        nextflow_versions = built_in_nextflow_versions(execution_platform)
    if nextflow_version is None:
        nextflow_version = _default_nextflow_version(execution_platform, is_module,
                                                     nextflow_versions, verbose)
    if nextflow_version == NEXTFLOW_LATEST:
        nextflow_version = nextflow_versions.latest
        print(f'You have specified Nextflow version \'{NEXTFLOW_LATEST}\' for '
              f'execution platform \'{execution_platform}\'. The workflow will use the '
              f'latest version available on Lifebit Platform: {nextflow_version}.')
    if is_module:
        nextflow_version = _platform_workflow_version(
            nextflow_version, execution_platform, workflow_name)
    nextflow_version = _validate_for_platform(nextflow_version, execution_platform,
                                              nextflow_versions)
    if nextflow_version not in DSL1_NEXTFLOW_VERSIONS:
        click.secho(
            f'The Nextflow version being used is: {nextflow_version}. This version '
            'requires the pipeline to be written in DSL2 and does not support DSL1.',
            fg='yellow', bold=True
        )
    return nextflow_version
