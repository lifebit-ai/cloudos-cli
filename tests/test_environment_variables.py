"""Tests for Nextflow runtime environment variable parsing and validation."""

import json

import pytest
from cloudos_cli.utils.environment_variables import (
    parse_environment_variables,
    merge_environment_variables,
    validate_environment_variables
)
from cloudos_cli.utils.nextflow_version import parse_nextflow_versions

SYNTAX_PARSER_V2 = [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]
NEXTFLOW_VERSIONS_INPUT = 'tests/test_data/nextflow_versions_{}.json'


def api_versions(execution_platform='aws'):
    """NextflowVersions built from the PROD response of the versions endpoint."""
    with open(NEXTFLOW_VERSIONS_INPUT.format(execution_platform)) as versions_file:
        return parse_nextflow_versions(json.load(versions_file), execution_platform)


class TestParseEnvironmentVariables:
    """Tests for parse_environment_variables."""

    def test_empty_input_returns_empty_list(self):
        assert parse_environment_variables(()) == []
        assert parse_environment_variables(None) == []

    def test_parses_name_value_pairs(self):
        assert parse_environment_variables(('NXF_SYNTAX_PARSER=v2',)) == SYNTAX_PARSER_V2

    def test_single_string_is_one_variable(self):
        assert parse_environment_variables('NXF_SYNTAX_PARSER=v2') == SYNTAX_PARSER_V2

    def test_value_can_contain_equals(self):
        assert parse_environment_variables(('NAME=a=b',)) == [{'name': 'NAME', 'value': 'a=b'}]

    def test_strips_whitespace(self):
        assert parse_environment_variables((' NXF_SYNTAX_PARSER = v2 ',)) == SYNTAX_PARSER_V2

    @pytest.mark.parametrize('env_var', ['NXF_SYNTAX_PARSER', 'NXF_SYNTAX_PARSER=', '=v2', ''])
    def test_malformed_variable_raises(self, env_var):
        with pytest.raises(ValueError, match='Use the form NAME=VALUE'):
            parse_environment_variables((env_var,))

    def test_duplicate_name_raises(self):
        with pytest.raises(ValueError, match='provided more than once'):
            parse_environment_variables(('NXF_SYNTAX_PARSER=v1', 'NXF_SYNTAX_PARSER=v2'))

    def test_more_than_maximum_raises(self):
        env_vars = tuple(f'VAR_{i}=x' for i in range(21))
        with pytest.raises(ValueError, match='The maximum is 20'):
            parse_environment_variables(env_vars)


class TestMergeEnvironmentVariables:
    """Tests for merge_environment_variables."""

    def test_override_replaces_same_name(self):
        original = [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v1'}]
        assert merge_environment_variables(original, SYNTAX_PARSER_V2) == SYNTAX_PARSER_V2

    def test_new_name_is_added(self):
        original = [{'name': 'OTHER', 'value': 'x'}]
        assert merge_environment_variables(original, SYNTAX_PARSER_V2) == original + SYNTAX_PARSER_V2

    def test_no_overrides_keeps_original(self):
        assert merge_environment_variables(SYNTAX_PARSER_V2, []) == SYNTAX_PARSER_V2

    def test_no_original(self):
        assert merge_environment_variables(None, SYNTAX_PARSER_V2) == SYNTAX_PARSER_V2

    def test_does_not_modify_original(self):
        original = [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v1'}]
        merge_environment_variables(original, SYNTAX_PARSER_V2)
        assert original == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v1'}]


class TestValidateEnvironmentVariables:
    """Tests for validate_environment_variables."""

    @pytest.mark.parametrize('version', ['25.04.8', '25.10.4', '26.04.6', 'latest'])
    @pytest.mark.parametrize('value', ['v1', 'v2'])
    def test_supported_version_and_value(self, version, value):
        validate_environment_variables([{'name': 'NXF_SYNTAX_PARSER', 'value': value}], version)

    def test_no_variables_skips_all_checks(self):
        validate_environment_variables([], '22.10.8', workflow_type='docker')

    def test_unsupported_name_raises(self):
        with pytest.raises(ValueError, match="'NXF_OTHER' is not supported. Supported environment "
                                             "variables: NXF_SYNTAX_PARSER"):
            validate_environment_variables([{'name': 'NXF_OTHER', 'value': 'v2'}], '25.10.4')

    def test_invalid_value_lists_allowed_values(self):
        with pytest.raises(ValueError, match="Invalid value 'v3'.*Allowed values: v1, v2"):
            validate_environment_variables([{'name': 'NXF_SYNTAX_PARSER', 'value': 'v3'}], '25.10.4')

    @pytest.mark.parametrize('version', ['22.10.8', '24.04.4'])
    def test_old_version_raises_with_supported_versions(self, version):
        with pytest.raises(ValueError, match=f'is not supported by Nextflow {version}, the version the '
                                             'job uses. Use one of these Nextflow versions: '
                                             '25.04.8, 25.10.4, 26.04.6.'):
            validate_environment_variables(SYNTAX_PARSER_V2, version)

    def test_version_note_is_included(self):
        with pytest.raises(ValueError, match='the version the job uses. It is the default. Use one of'):
            validate_environment_variables(SYNTAX_PARSER_V2, '24.04.4', version_note='It is the default.')

    def test_azure_explains_platform_limit(self):
        with pytest.raises(ValueError, match="azure execution platform only supports Nextflow 22.11.1-edge"):
            validate_environment_variables(SYNTAX_PARSER_V2, '22.11.1-edge', execution_platform='azure')

    @pytest.mark.parametrize('platform, platform_versions', [('azure', '22.11.1-edge'), ('hpc', '22.10.8')])
    @pytest.mark.parametrize('version', ['25.10.4', 'latest'])
    def test_platform_without_compatible_version_rejects_any_version(self, platform, platform_versions, version):
        """Azure and HPC are rejected even when a recent version is requested (e.g. from the SDK)."""
        with pytest.raises(ValueError, match=f'{platform} execution platform only supports Nextflow {platform_versions}'):
            validate_environment_variables(SYNTAX_PARSER_V2, version, execution_platform=platform)

    def test_platform_workflow_raises(self):
        with pytest.raises(ValueError, match="can't be used with Lifebit Platform Workflows"):
            validate_environment_variables(SYNTAX_PARSER_V2, '25.10.4', is_module=True)

    def test_platform_workflow_without_variables_is_allowed(self):
        validate_environment_variables([], '22.10.8', is_module=True)

    def test_hpc_explains_platform_limit(self):
        with pytest.raises(ValueError, match="hpc execution platform only supports Nextflow 22.10.8"):
            validate_environment_variables(SYNTAX_PARSER_V2, '22.10.8', execution_platform='hpc')

    def test_unparsable_version_raises(self):
        with pytest.raises(ValueError, match='is not supported by Nextflow None'):
            validate_environment_variables(SYNTAX_PARSER_V2, None)

    @pytest.mark.parametrize('workflow_type', ['wdl', 'docker'])
    def test_non_nextflow_workflow_raises(self, workflow_type):
        with pytest.raises(ValueError, match='only supported for Nextflow workflows'):
            validate_environment_variables(SYNTAX_PARSER_V2, '25.10.4', workflow_type=workflow_type)


class TestValidateEnvironmentVariablesWithApiVersions:
    """validate_environment_variables with the allowlist returned by the API."""

    @pytest.mark.parametrize('version', ['25.04.8', '25.10.4', '26.04.6', 'latest'])
    def test_supported_version(self, version):
        validate_environment_variables(SYNTAX_PARSER_V2, version, nextflow_versions=api_versions())

    @pytest.mark.parametrize('version', ['22.10.8', '24.04.4'])
    def test_version_without_the_variable_lists_compatible_versions(self, version):
        with pytest.raises(ValueError, match='Use one of these Nextflow versions: 25.04.8, 25.10.4, 26.04.6.'):
            validate_environment_variables(SYNTAX_PARSER_V2, version, nextflow_versions=api_versions())

    def test_unsupported_name_lists_api_names(self):
        with pytest.raises(ValueError, match="'NXF_OTHER' is not supported. Supported environment "
                                             "variables: NXF_SYNTAX_PARSER."):
            validate_environment_variables([{'name': 'NXF_OTHER', 'value': 'x'}], '26.04.6',
                                           nextflow_versions=api_versions())

    def test_invalid_value_lists_api_values(self):
        with pytest.raises(ValueError, match='Allowed values: v1, v2.'):
            validate_environment_variables([{'name': 'NXF_SYNTAX_PARSER', 'value': 'v3'}], '26.04.6',
                                           nextflow_versions=api_versions())

    def test_new_variable_from_api_is_accepted(self):
        """A variable the CLI doesn't know is accepted when the API allows it."""
        content = {'nextflowVersions': [{'version': '27.04.0', 'environmentVariables': [
            {'name': 'NXF_NEW', 'type': 'boolean'},
            {'name': 'NXF_FREE', 'type': 'string'}]}]}
        versions = parse_nextflow_versions(content, 'aws')
        validate_environment_variables([{'name': 'NXF_NEW', 'value': 'true'},
                                        {'name': 'NXF_FREE', 'value': 'anything'}], '27.04.0',
                                       nextflow_versions=versions)
        with pytest.raises(ValueError, match='Allowed values: true, false.'):
            validate_environment_variables([{'name': 'NXF_NEW', 'value': 'yes'}], '27.04.0',
                                           nextflow_versions=versions)

    @pytest.mark.parametrize('platform, platform_versions', [('azure', '22.11.1-edge'), ('hpc', '22.10.8')])
    def test_platform_without_the_variable(self, platform, platform_versions):
        with pytest.raises(ValueError, match=f'{platform} execution platform only supports Nextflow '
                                             f'{platform_versions}, which doesn\'t accept it'):
            validate_environment_variables(SYNTAX_PARSER_V2, platform_versions, execution_platform=platform,
                                           nextflow_versions=api_versions(platform))

    @staticmethod
    def differing_allowlists():
        """24.04.4 accepts no variable, 25.04.8 only v1 and 25.10.4 only v2."""
        def definition(values):
            return [{'name': 'NXF_SYNTAX_PARSER', 'type': 'enum', 'allowedValues': values}]
        content = {'nextflowVersions': [
            {'version': '24.04.4', 'environmentVariables': []},
            {'version': '25.04.8', 'environmentVariables': definition(['v1'])},
            {'version': '25.10.4', 'environmentVariables': definition(['v2'])}]}
        return parse_nextflow_versions(content, 'aws')

    def test_version_is_checked_before_value(self):
        """An incompatible version is reported, not the values of another version."""
        with pytest.raises(ValueError, match='not supported by Nextflow 24.04.4.*'
                                             'Use one of these Nextflow versions: 25.04.8, 25.10.4.'):
            validate_environment_variables(SYNTAX_PARSER_V2, '24.04.4',
                                           nextflow_versions=self.differing_allowlists())

    def test_values_come_from_the_job_version(self):
        versions = self.differing_allowlists()
        validate_environment_variables(SYNTAX_PARSER_V2, '25.10.4', nextflow_versions=versions)
        with pytest.raises(ValueError, match='Allowed values: v1.'):
            validate_environment_variables(SYNTAX_PARSER_V2, '25.04.8', nextflow_versions=versions)
