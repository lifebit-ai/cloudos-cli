"""Tests for Nextflow version resolution utilities."""

import json

import pytest
import requests
import responses
import rich_click as click
from unittest.mock import MagicMock, patch
from cloudos_cli.clos import Cloudos
from cloudos_cli.utils.errors import BadRequestException
from cloudos_cli.utils.nextflow_version import (
    built_in_nextflow_versions,
    fetch_nextflow_versions,
    parse_nextflow_versions,
    resolve_nextflow_version,
    version_tuple
)
from cloudos_cli.constants import (
    AWS_NEXTFLOW_LATEST,
    AZURE_NEXTFLOW_LATEST,
    HPC_NEXTFLOW_LATEST,
    PLATFORM_WORKFLOW_NEXTFLOW_VERSION,
    USER_WORKFLOW_NEXTFLOW_VERSION,
    AWS_NEXTFLOW_VERSIONS,
    NEXTFLOW_VERSIONS_RETRIES,
    NEXTFLOW_VERSIONS_TIMEOUT
)

NEXTFLOW_VERSIONS_INPUT = 'tests/test_data/nextflow_versions_{}.json'


def api_response(execution_platform='aws'):
    """The PROD response of GET /api/v1/jobs/nextflow/versions."""
    with open(NEXTFLOW_VERSIONS_INPUT.format(execution_platform)) as versions_file:
        return json.load(versions_file)


def api_versions(execution_platform='aws'):
    return parse_nextflow_versions(api_response(execution_platform), execution_platform)


class TestResolveNextflowVersion:
    """Test cases for resolve_nextflow_version function."""
    
    def test_default_azure_version(self):
        """Test that Azure always defaults to AZURE_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version=None,
            execution_platform='azure',
            is_module=False
        )
        assert result == AZURE_NEXTFLOW_LATEST
    
    def test_default_hpc_version(self):
        """Test that HPC always defaults to HPC_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version=None,
            execution_platform='hpc',
            is_module=False
        )
        assert result == HPC_NEXTFLOW_LATEST
    
    def test_default_aws_platform_workflow(self):
        """Test that AWS Platform workflows default to PLATFORM_WORKFLOW_NEXTFLOW_VERSION."""
        result = resolve_nextflow_version(
            nextflow_version=None,
            execution_platform='aws',
            is_module=True
        )
        assert result == PLATFORM_WORKFLOW_NEXTFLOW_VERSION
    
    def test_default_aws_user_workflow(self):
        """Test that AWS user-imported workflows default to USER_WORKFLOW_NEXTFLOW_VERSION."""
        result = resolve_nextflow_version(
            nextflow_version=None,
            execution_platform='aws',
            is_module=False
        )
        assert result == USER_WORKFLOW_NEXTFLOW_VERSION
    
    def test_latest_resolution_aws(self):
        """Test that 'latest' resolves to AWS_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version='latest',
            execution_platform='aws',
            is_module=False
        )
        assert result == AWS_NEXTFLOW_LATEST
    
    def test_latest_resolution_azure(self):
        """Test that 'latest' resolves to AZURE_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version='latest',
            execution_platform='azure',
            is_module=False
        )
        assert result == AZURE_NEXTFLOW_LATEST
    
    def test_latest_resolution_hpc(self):
        """Test that 'latest' resolves to HPC_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version='latest',
            execution_platform='hpc',
            is_module=False
        )
        assert result == HPC_NEXTFLOW_LATEST
    
    def test_platform_workflow_forces_azure_version(self):
        """Test that Platform workflows on Azure are forced to AZURE_NEXTFLOW_LATEST."""
        result = resolve_nextflow_version(
            nextflow_version='24.04.4',  # User tries different version
            execution_platform='azure',
            is_module=True,
            workflow_name='test-workflow'
        )
        assert result == AZURE_NEXTFLOW_LATEST
    
    def test_platform_workflow_forces_aws_version(self):
        """Test that Platform workflows on AWS are forced to PLATFORM_WORKFLOW_NEXTFLOW_VERSION."""
        result = resolve_nextflow_version(
            nextflow_version='24.04.4',  # User tries different version
            execution_platform='aws',
            is_module=True,
            workflow_name='test-workflow'
        )
        assert result == PLATFORM_WORKFLOW_NEXTFLOW_VERSION
    
    def test_valid_aws_version_accepted(self):
        """Test that valid AWS versions are accepted."""
        for version in AWS_NEXTFLOW_VERSIONS:
            result = resolve_nextflow_version(
                nextflow_version=version,
                execution_platform='aws',
                is_module=False
            )
            assert result == version
    
    def test_invalid_aws_version_raises_error(self):
        """Test that invalid AWS version raises BadParameter."""
        with pytest.raises(click.BadParameter, match='Unsupported Nextflow version'):
            resolve_nextflow_version(
                nextflow_version='99.99.99',
                execution_platform='aws',
                is_module=False
            )
    
    def test_invalid_hpc_version_raises_error(self):
        """Test that invalid HPC version raises BadParameter."""
        with pytest.raises(click.BadParameter, match='Unsupported Nextflow version'):
            resolve_nextflow_version(
                nextflow_version='24.04.4',  # Not supported on HPC
                execution_platform='hpc',
                is_module=False
            )
    
    def test_azure_invalid_version_auto_corrects(self):
        """Test that Azure auto-corrects invalid versions with warning."""
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            result = resolve_nextflow_version(
                nextflow_version='24.04.4',  # Not supported on Azure
                execution_platform='azure',
                is_module=False
            )
            assert result == AZURE_NEXTFLOW_LATEST
            # Verify warning was displayed
            mock_secho.assert_called_once()
            assert 'Warning' in mock_secho.call_args[0][0]
    
    def test_verbose_output(self, capsys):
        """Test that verbose flag produces output."""
        resolve_nextflow_version(
            nextflow_version=None,
            execution_platform='aws',
            is_module=True,
            verbose=True
        )
        captured = capsys.readouterr()
        assert 'Using default Nextflow version' in captured.out
    
    def test_dsl2_warning_for_new_versions(self):
        """Test that DSL2 warning is displayed for newer versions."""
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            resolve_nextflow_version(
                nextflow_version=USER_WORKFLOW_NEXTFLOW_VERSION,
                execution_platform='aws',
                is_module=False
            )
            # Should have warning about DSL2
            mock_secho.assert_called_once()
            assert 'DSL2' in mock_secho.call_args[0][0]
    
    def test_no_dsl2_warning_for_legacy_versions(self):
        """Test that no DSL2 warning for legacy versions."""
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            resolve_nextflow_version(
                nextflow_version=PLATFORM_WORKFLOW_NEXTFLOW_VERSION,
                execution_platform='aws',
                is_module=False
            )
            # Should not have any warnings
            mock_secho.assert_not_called()


class TestNextflowVersionsFromApi:
    """Parsing the versions endpoint and resolving versions against it."""

    def test_parse_api_response(self):
        versions = api_versions()
        assert versions.from_api
        assert versions.default_version == '22.10.8'
        assert versions.names == ['22.10.8', '24.04.4', '25.04.8', '25.10.4', '26.04.6']
        assert versions.get('26.04.6').environment_variables == {'NXF_SYNTAX_PARSER': ('v1', 'v2')}
        assert versions.get('24.04.4').environment_variables == {}
        assert versions.get('99.0.0') is None

    @pytest.mark.parametrize('platform, latest', [('aws', '26.04.6'), ('azure', '22.11.1-edge'),
                                                  ('hpc', '22.10.8')])
    def test_latest_is_highest_api_version(self, platform, latest):
        assert api_versions(platform).latest == latest

    def test_latest_compares_versions_numerically(self):
        content = {'nextflowVersions': [{'version': '9.10.0'}, {'version': '27.1.0'},
                                        {'version': '27.10.0'}, {'version': 'not-a-version'}]}
        assert parse_nextflow_versions(content, 'aws').latest == '27.10.0'

    def test_response_without_environment_variables_uses_built_in_allowlist(self):
        """Older API versions don't return environmentVariables."""
        content = {'nextflowVersions': [{'version': '24.04.4'}, {'version': '25.10.4'}]}
        versions = parse_nextflow_versions(content, 'aws')
        assert versions.get('24.04.4').environment_variables == {}
        assert versions.get('25.10.4').environment_variables == {'NXF_SYNTAX_PARSER': ('v1', 'v2')}

    @pytest.mark.parametrize('content', [{}, {'nextflowVersions': []}, [], None])
    def test_empty_response_raises(self, content):
        with pytest.raises(ValueError, match='no Nextflow versions'):
            parse_nextflow_versions(content, 'aws')

    @pytest.mark.parametrize('version', [None, '', 26])
    def test_malformed_version_entry_raises(self, version):
        content = {'nextflowVersions': [{'version': '25.10.4'}, {'version': version}]}
        with pytest.raises(ValueError, match='invalid Nextflow version in the response'):
            parse_nextflow_versions(content, 'aws')

    def test_fetch_falls_back_on_malformed_version_entry(self):
        cloudos = MagicMock()
        cloudos.get_nextflow_versions.return_value = {'nextflowVersions': [{'version': None}]}
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            versions = fetch_nextflow_versions(cloudos, workspace_id='ws', execution_platform='aws')
        assert not versions.from_api
        assert 'invalid Nextflow version' in mock_secho.call_args[0][0]

    @pytest.mark.parametrize('allowed_values', ['v2', [1], ['v1', None],
                                                {'v2': 'v2'}, 2, False, {}, '', 0])
    def test_invalid_allowed_values_raise(self, allowed_values):
        """A string would become ('v', '2') and reject a valid value."""
        content = {'nextflowVersions': [{'version': '25.10.4', 'environmentVariables': [
            {'name': 'NXF_SYNTAX_PARSER', 'allowedValues': allowed_values}]}]}
        with pytest.raises(ValueError, match='invalid allowedValues in the response'):
            parse_nextflow_versions(content, 'aws')

    @pytest.mark.parametrize('definition', [{'name': 'NXF_X'},
                                            {'name': 'NXF_X', 'allowedValues': None},
                                            {'name': 'NXF_X', 'allowedValues': []}])
    def test_missing_or_empty_allowed_values_are_unrestricted(self, definition):
        content = {'nextflowVersions': [{'version': '25.10.4',
                                         'environmentVariables': [definition]}]}
        versions = parse_nextflow_versions(content, 'aws')
        assert versions.get('25.10.4').environment_variables == {'NXF_X': None}

    @pytest.mark.parametrize('default_version', [1, '', '99.0.0', ['22.11.1-edge']])
    def test_invalid_default_version_raises(self, default_version):
        content = {**api_response('azure'), 'defaultVersion': default_version}
        with pytest.raises(ValueError,
                           match='invalid default Nextflow version in the response'):
            parse_nextflow_versions(content, 'azure')

    @pytest.mark.parametrize('content', [
        {'nextflowVersions': [{'version': '22.11.1-edge'}]},
        {'defaultVersion': None, 'nextflowVersions': [{'version': '22.11.1-edge'}]},
    ])
    def test_missing_default_version_is_valid(self, content):
        versions = parse_nextflow_versions(content, 'azure')
        assert versions.default_version is None
        assert resolve_on_azure(None, versions) == '22.11.1-edge'

    @pytest.mark.parametrize('content, error', [
        ({'nextflowVersions': [{'version': '25.10.4', 'environmentVariables': [
            {'name': 'NXF_SYNTAX_PARSER', 'allowedValues': 'v2'}]}]},
         'invalid allowedValues'),
        ({'defaultVersion': 1, 'nextflowVersions': [{'version': '22.11.1-edge'}]},
         'invalid default Nextflow version'),
    ])
    def test_fetch_falls_back_on_invalid_field(self, content, error):
        cloudos = MagicMock()
        cloudos.get_nextflow_versions.return_value = content
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            versions = fetch_nextflow_versions(cloudos, workspace_id='ws',
                                               execution_platform='azure')
        assert not versions.from_api
        assert versions.default_version == '22.11.1-edge'
        assert error in mock_secho.call_args[0][0]

    def test_version_tuple_ignores_suffix(self):
        assert version_tuple('22.11.1-edge') == (22, 11, 1)
        assert version_tuple('latest') is None

    @pytest.mark.parametrize('platform', ['aws', 'azure', 'hpc'])
    def test_built_in_versions_match_constants(self, platform):
        versions = built_in_nextflow_versions(platform)
        assert not versions.from_api
        assert versions.names == api_versions(platform).names

    def test_fetch_returns_api_versions(self):
        cloudos = MagicMock()
        cloudos.get_nextflow_versions.return_value = api_response()
        versions = fetch_nextflow_versions(cloudos, workspace_id='ws', execution_platform='aws',
                                           verify=False)
        cloudos.get_nextflow_versions.assert_called_once_with('ws', 'aws', verify=False)
        assert versions.from_api
        assert versions.latest == '26.04.6'

    @pytest.mark.parametrize('error', [
        requests.exceptions.ConnectionError('refused'),
        requests.exceptions.RetryError('too many 500 error responses'),
        BadRequestException(MagicMock(status_code=404, json=MagicMock(return_value={'message': 'Not found'}))),
        ValueError('the response has no Nextflow versions'),
    ])
    def test_fetch_falls_back_to_built_in_versions_with_warning(self, error):
        cloudos = MagicMock()
        cloudos.get_nextflow_versions.side_effect = error
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            versions = fetch_nextflow_versions(cloudos, workspace_id='ws', execution_platform='aws')
        assert not versions.from_api
        assert versions.names == AWS_NEXTFLOW_VERSIONS
        assert 'could not get the supported Nextflow versions' in mock_secho.call_args[0][0]

    @pytest.mark.parametrize('version', ['26.04.6', 'latest'])
    def test_resolve_accepts_api_version(self, version):
        result = resolve_nextflow_version(nextflow_version=version, execution_platform='aws',
                                          is_module=False, nextflow_versions=api_versions())
        assert result == '26.04.6'

    def test_resolve_accepts_new_api_version_unknown_to_cli(self):
        """A version added to the API later works without a CLI release."""
        content = api_response()
        content['nextflowVersions'].append({'version': '27.04.0', 'environmentVariables': []})
        versions = parse_nextflow_versions(content, 'aws')
        for requested in ('27.04.0', 'latest'):
            assert resolve_nextflow_version(nextflow_version=requested, execution_platform='aws',
                                            is_module=False, nextflow_versions=versions) == '27.04.0'

    def test_resolve_rejects_version_missing_from_api(self):
        with pytest.raises(click.BadParameter, match="Supported versions are: 22.10.8, 24.04.4, 25.04.8, "
                                                     "25.10.4, 26.04.6, or 'latest'"):
            resolve_nextflow_version(nextflow_version='25.10.3', execution_platform='aws',
                                     is_module=False, nextflow_versions=api_versions())

    def test_resolve_latest_platform_workflow_keeps_fixed_version(self):
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            result = resolve_nextflow_version(nextflow_version='latest', execution_platform='aws',
                                              is_module=True, workflow_name='wf',
                                              nextflow_versions=api_versions())
        assert result == PLATFORM_WORKFLOW_NEXTFLOW_VERSION
        assert "'wf' is a Lifebit Platform Workflow" in mock_secho.call_args[0][0]
        assert '26.04.6 can\'t be used' in mock_secho.call_args[0][0]

    def test_resolve_default_user_workflow_keeps_24_04_4_while_supported(self):
        result = resolve_nextflow_version(nextflow_version=None,
                                          execution_platform='aws', is_module=False,
                                          nextflow_versions=api_versions())
        assert result == USER_WORKFLOW_NEXTFLOW_VERSION

    @pytest.mark.parametrize('default_version, expected', [('25.10.4', '25.10.4'),
                                                           (None, '26.04.6')])
    def test_resolve_default_user_workflow_when_24_04_4_is_retired(
            self, default_version, expected):
        """The API's default is used, or the newest version if it has none."""
        content = api_response()
        content['defaultVersion'] = default_version
        content['nextflowVersions'] = [
            item for item in content['nextflowVersions']
            if item['version'] != USER_WORKFLOW_NEXTFLOW_VERSION]
        versions = parse_nextflow_versions(content, 'aws')
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            result = resolve_nextflow_version(nextflow_version=None,
                                              execution_platform='aws',
                                              is_module=False,
                                              nextflow_versions=versions)
        assert result == expected
        assert 'Unsupported' not in str(mock_secho.call_args_list)

    @pytest.mark.parametrize('platform, expected', [('azure', '22.11.1-edge'), ('hpc', '22.10.8')])
    def test_resolve_default_uses_api_default_on_fixed_platforms(self, platform, expected):
        result = resolve_nextflow_version(nextflow_version=None, execution_platform=platform,
                                          is_module=False, nextflow_versions=api_versions(platform))
        assert result == expected

    def test_get_nextflow_versions_non_json_response_falls_back(self):
        """A Lifebit Platform without the endpoint may answer with an HTML page."""
        cloudos = Cloudos('http://cloudos.lifebit.ai', 'key', None)
        with responses.RequestsMock() as rsps:
            rsps.add(responses.GET,
                     'http://cloudos.lifebit.ai/api/v1/jobs/nextflow/versions'
                     '?executionPlatform=aws&teamId=ws',
                     body='<html></html>', status=200)
            with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
                versions = fetch_nextflow_versions(cloudos, workspace_id='ws',
                                                   execution_platform='aws')
        assert not versions.from_api
        assert 'the response is not JSON' in mock_secho.call_args[0][0]

    def test_get_nextflow_versions_uses_timeout_and_few_retries(self):
        """A server that never answers must lead to the fallback, not a hang."""
        cloudos = Cloudos('http://cloudos.lifebit.ai', 'key', None)
        with patch('cloudos_cli.clos.retry_requests_get') as mock_get:
            mock_get.return_value.status_code = 200
            mock_get.return_value.json.return_value = api_response()
            cloudos.get_nextflow_versions('ws', 'aws')
        kwargs = mock_get.call_args.kwargs
        assert kwargs['timeout'] == NEXTFLOW_VERSIONS_TIMEOUT
        assert kwargs['total'] == NEXTFLOW_VERSIONS_RETRIES

    def test_fetch_falls_back_on_read_timeout(self):
        cloudos = Cloudos('http://cloudos.lifebit.ai', 'key', None)
        with responses.RequestsMock() as rsps:
            rsps.add(responses.GET,
                     'http://cloudos.lifebit.ai/api/v1/jobs/nextflow/versions'
                     '?executionPlatform=aws&teamId=ws',
                     body=requests.exceptions.ReadTimeout('read timed out'))
            with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
                versions = fetch_nextflow_versions(cloudos, workspace_id='ws',
                                                   execution_platform='aws')
        assert not versions.from_api
        assert 'read timed out' in mock_secho.call_args[0][0]


def resolve_on_azure(requested, versions=None):
    """Resolve a version for a user workflow on Azure, with the PROD API versions."""
    return resolve_nextflow_version(nextflow_version=requested,
                                    execution_platform='azure', is_module=False,
                                    nextflow_versions=versions or api_versions('azure'))


class TestAzureSingleVersion:
    """Azure only supports 22.11.1-edge: every request must end on that version."""

    def test_explicit_edge_version_is_accepted_without_warning(self):
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            result = resolve_on_azure('22.11.1-edge')
        assert result == '22.11.1-edge'
        mock_secho.assert_not_called()

    @pytest.mark.parametrize('requested', ['22.11.1', 'foo', '22.10.8', '26.04.6'])
    def test_other_versions_switch_to_edge_with_warning(self, requested):
        """A near miss, a typo or an AWS version switch to the only Azure version."""
        with patch('cloudos_cli.utils.nextflow_version.click.secho') as mock_secho:
            result = resolve_on_azure(requested)
        assert result == '22.11.1-edge'
        message = mock_secho.call_args[0][0]
        assert f"Nextflow version '{requested}' is not supported" in message
        assert ('Azure only supports: 22.11.1-edge. '
                'Switching to use 22.11.1-edge') in message

    @pytest.mark.parametrize('requested', ['latest', None, '26.04.6'])
    def test_api_down_falls_back_to_edge(self, requested):
        cloudos = MagicMock()
        error = requests.exceptions.ConnectionError('refused')
        cloudos.get_nextflow_versions.side_effect = error
        with patch('cloudos_cli.utils.nextflow_version.click.secho'):
            versions = fetch_nextflow_versions(cloudos, workspace_id='ws',
                                               execution_platform='azure')
            result = resolve_on_azure(requested, versions)
        assert not versions.from_api
        assert versions.names == ['22.11.1-edge']
        assert result == '22.11.1-edge'

    def test_second_edge_version_from_api(self):
        """With a newer Azure version, 'latest' picks it; the default doesn't change."""
        content = api_response('azure')
        content['nextflowVersions'].append({'version': '23.04.0-edge'})
        versions = parse_nextflow_versions(content, 'azure')
        requests_and_results = {'latest': '23.04.0-edge', None: '22.11.1-edge',
                                '22.11.1-edge': '22.11.1-edge',
                                '23.04.0-edge': '23.04.0-edge',
                                '23.04.0': '22.11.1-edge'}
        with patch('cloudos_cli.utils.nextflow_version.click.secho'):
            resolved = {requested: resolve_on_azure(requested, versions)
                        for requested in requests_and_results}
        assert resolved == requests_and_results
