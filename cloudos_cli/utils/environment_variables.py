"""Parsing and validation of Nextflow runtime environment variables (e.g. NXF_SYNTAX_PARSER)."""

from cloudos_cli.constants import (
    NEXTFLOW_ENVIRONMENT_VARIABLES,
    MAX_NEXTFLOW_ENVIRONMENT_VARIABLES,
    NEXTFLOW_LATEST
)
from cloudos_cli.utils.nextflow_version import (
    AllowedValues,
    NextflowVersions,
    built_in_nextflow_versions
)


def parse_environment_variables(environment_variable):
    """Parse 'NAME=VALUE' strings into the job payload format.

    Parameters
    ----------
    environment_variable : tuple, list or str
        Environment variables in the form ('NXF_SYNTAX_PARSER=v2', ...). A single
        string is accepted as one variable.

    Returns
    -------
    list
        A list of {'name': NAME, 'value': VALUE} dicts, in the given order.

    Raises
    ------
    ValueError
        If a variable is not in the form NAME=VALUE, a name is repeated or there
        are more than MAX_NEXTFLOW_ENVIRONMENT_VARIABLES variables.
    """
    if not environment_variable:
        return []
    if isinstance(environment_variable, str):
        environment_variable = (environment_variable,)
    parsed = []
    names = set()
    for env_var in environment_variable:
        name, sep, value = str(env_var).partition('=')
        name = name.strip()
        value = value.strip()
        if not sep or not name or not value:
            raise ValueError(f"Invalid environment variable '{env_var}'. Use the form NAME=VALUE, "
                             "e.g. NXF_SYNTAX_PARSER=v2.")
        if name in names:
            raise ValueError(f"Environment variable '{name}' was provided more than once.")
        names.add(name)
        parsed.append({'name': name, 'value': value})
    if len(parsed) > MAX_NEXTFLOW_ENVIRONMENT_VARIABLES:
        raise ValueError(f'Too many environment variables ({len(parsed)}). The maximum is '
                         f'{MAX_NEXTFLOW_ENVIRONMENT_VARIABLES}.')
    return parsed


def merge_environment_variables(original, overrides):
    """Merge environment variable overrides into the ones of an existing job.

    A variable in `overrides` replaces the one with the same name in `original`;
    new names are added at the end. Both arguments are lists of {'name', 'value'} dicts.
    """
    merged = [{'name': env_var['name'], 'value': env_var['value']} for env_var in (original or [])]
    for override in overrides or []:
        for env_var in merged:
            if env_var['name'] == override['name']:
                env_var['value'] = override['value']
                break
        else:
            merged.append({'name': override['name'], 'value': override['value']})
    return merged


def _supported_names(nextflow_versions: NextflowVersions) -> list[str]:
    names = []
    for info in nextflow_versions.versions:
        names.extend(name for name in info.environment_variables if name not in names)
    return names


def _check_name(
    name: str,
    nextflow_versions: NextflowVersions,
    compatible: list[str]
) -> None:
    if compatible:
        return
    platform = nextflow_versions.execution_platform
    supported_names = _supported_names(nextflow_versions)
    if name in NEXTFLOW_ENVIRONMENT_VARIABLES and not supported_names:
        # A known variable on a platform where no version accepts any (Azure, HPC)
        raise ValueError(f"Environment variable '{name}' can't be used: the {platform} "
                         "execution platform only supports Nextflow "
                         f"{', '.join(nextflow_versions.names)}, which doesn't "
                         "accept it.")
    supported = ', '.join(supported_names) or 'none'
    raise ValueError(f"Environment variable '{name}' is not supported. "
                     f"Supported environment variables: {supported}.")


def _allowed_values(
    name: str,
    nextflow_version: str | None,
    nextflow_versions: NextflowVersions,
    compatible: list[str]
) -> AllowedValues:
    info = nextflow_versions.get(nextflow_version)
    if info is None or name not in info.environment_variables:
        info = nextflow_versions.get(compatible[0])
    return info.environment_variables[name]


def _validate_environment_variable(
    env_var: dict[str, str],
    nextflow_version: str | None,
    nextflow_versions: NextflowVersions,
    version_note: str | None
) -> None:
    name = env_var['name']
    value = env_var['value']
    compatible = [info.version for info in nextflow_versions.versions
                  if name in info.environment_variables]
    _check_name(name, nextflow_versions, compatible)
    allowed_values = _allowed_values(name, nextflow_version, nextflow_versions,
                                     compatible)
    if allowed_values is not None and value not in allowed_values:
        raise ValueError(f"Invalid value '{value}' for environment variable '{name}'. "
                         f"Allowed values: {', '.join(allowed_values)}.")
    if nextflow_version not in compatible:
        note = f'{version_note} ' if version_note else ''
        raise ValueError(f"Environment variable '{name}' is not supported by Nextflow "
                         f"{nextflow_version}, the version the job uses. {note}"
                         "Use one of these Nextflow versions: "
                         f"{', '.join(compatible)}.")


def validate_environment_variables(
    environment_variables: list[dict[str, str]],
    nextflow_version: str | None,
    workflow_type: str = 'nextflow',
    execution_platform: str = 'aws',
    version_note: str | None = None,
    is_module: bool = False,
    nextflow_versions: NextflowVersions | None = None
) -> None:
    """Check environment variables against the allowlist before submitting a job.

    Mirrors the api-server validation: only Nextflow jobs, only names and values the
    job's Nextflow version accepts.

    Parameters:
    -----------
    environment_variables: list
        A list of {'name': NAME, 'value': VALUE} dicts, as returned by
        parse_environment_variables.
    nextflow_version: string
        The Nextflow version of the job. 'latest' is resolved for the execution
        platform.
    workflow_type: string
        The workflow type: 'nextflow', 'wdl' or 'docker'.
    execution_platform: string
        The execution platform: 'aws', 'azure' or 'hpc'.
    version_note: string
        Extra sentence added to the error when the Nextflow version doesn't accept a
        variable, e.g. to explain that the version is a default.
    is_module: boolean
        Whether the workflow is a Lifebit Platform Workflow. Platform Workflows always
        run with a fixed Nextflow version, so environment variables can't be used
        with them.
    nextflow_versions: NextflowVersions
        The supported versions and the variables each one accepts, as returned by
        fetch_nextflow_versions. When None, the versions built into the CLI are used.

    Raises:
    -------
        ValueError: With a message explaining what is wrong and how to fix it.
    """
    if not environment_variables:
        return
    if workflow_type != 'nextflow':
        raise ValueError('Environment variables are only supported for Nextflow '
                         f'workflows. This workflow is of type \'{workflow_type}\'.')
    if is_module:
        raise ValueError('Environment variables can\'t be used with Lifebit Platform '
                         'Workflows, which always run with a fixed Nextflow version.')
    if nextflow_versions is None:
        nextflow_versions = built_in_nextflow_versions(execution_platform)
    if nextflow_version == NEXTFLOW_LATEST:
        nextflow_version = nextflow_versions.latest
    for env_var in environment_variables:
        _validate_environment_variable(env_var, nextflow_version, nextflow_versions,
                                       version_note)
