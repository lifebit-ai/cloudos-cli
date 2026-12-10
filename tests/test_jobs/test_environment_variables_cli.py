"""pytest for --environment-variable in 'cloudos job run', 'job clone' and 'job resume' (LP-112224).

The API classes are mocked: the tests check that valid variables reach the job submission
and that invalid ones fail fast with a clear message, before any job is submitted.
"""
import json

import click
import mock
import pytest
import requests
from click.testing import CliRunner
from cloudos_cli.jobs.cli import run, job

NEXTFLOW_VERSIONS_INPUT = 'tests/test_data/nextflow_versions_{}.json'
BASE_ARGS = ['--apikey', 'xxx', '--cloudos-url', 'http://cloudos.lifebit.ai',
             '--workspace-id', 'ws', '--project-name', 'proj', '--workflow-name', 'wf']


@pytest.fixture(autouse=True)
def no_profile_config():
    """Skip profile loading: every option is given on the command line."""
    with mock.patch('cloudos_cli.configure.configure.ConfigurationProfile.load_profile_and_validate_data',
                    return_value={}):
        yield


def nextflow_versions_response(workspace_id, execution_platform, verify=True):
    """The PROD response of GET /api/v1/jobs/nextflow/versions for the execution platform."""
    with open(NEXTFLOW_VERSIONS_INPUT.format(execution_platform)) as versions_file:
        return json.load(versions_file)


def invoke_run(extra_args, is_module=False, workflow_type='nextflow',
               versions_side_effect=nextflow_versions_response):
    """Invoke 'job run' with mocked API classes; returns (result, mocked Job class)."""
    with mock.patch('cloudos_cli.jobs.cli.Cloudos') as cloudos_cls, \
            mock.patch('cloudos_cli.jobs.cli.jb.Job') as job_cls, \
            mock.patch('cloudos_cli.jobs.cli.Queue'):
        cloudos_cls.return_value.detect_workflow.return_value = workflow_type
        cloudos_cls.return_value.is_module.return_value = is_module
        cloudos_cls.return_value.get_nextflow_versions.side_effect = versions_side_effect
        job_cls.return_value.send_job.return_value = 'job123'
        job_cls.return_value.get_job_status.return_value.content = b'{"status": "initializing"}'
        result = CliRunner().invoke(run, BASE_ARGS + extra_args)
    return result, job_cls


@pytest.mark.parametrize('value', ['v1', 'v2'])
def test_run_passes_environment_variable_to_send_job(value):
    result, job_cls = invoke_run(['--nextflow-version', '25.10.4',
                                  '--environment-variable', f'NXF_SYNTAX_PARSER={value}'])
    assert result.exit_code == 0, result.output
    assert f'Environment variable: NXF_SYNTAX_PARSER={value}' in result.output
    send_kwargs = job_cls.return_value.send_job.call_args.kwargs
    assert send_kwargs['environment_variable'] == (f'NXF_SYNTAX_PARSER={value}',)
    assert send_kwargs['nextflow_version'] == '25.10.4'


def test_run_without_environment_variable_sends_empty_tuple():
    result, job_cls = invoke_run(['--nextflow-version', '25.10.4'])
    assert result.exit_code == 0, result.output
    assert job_cls.return_value.send_job.call_args.kwargs['environment_variable'] == ()


@pytest.mark.parametrize('extra_args, error', [
    (['--nextflow-version', '24.04.4', '--environment-variable', 'NXF_SYNTAX_PARSER=v2'],
     'is not supported by Nextflow 24.04.4'),
    (['--nextflow-version', '25.10.4', '--environment-variable', 'NXF_OTHER=v2'],
     "'NXF_OTHER' is not supported"),
    (['--nextflow-version', '25.10.4', '--environment-variable', 'NXF_SYNTAX_PARSER=v3'],
     'Allowed values: v1, v2'),
    (['--nextflow-version', '25.10.4', '--environment-variable', 'NXF_SYNTAX_PARSER'],
     'Use the form NAME=VALUE'),
])
def test_run_fails_fast_without_submitting(extra_args, error):
    result, job_cls = invoke_run(extra_args)
    assert result.exit_code != 0
    assert error in str(result.exception)
    job_cls.assert_not_called()


def test_run_default_version_explains_missing_nextflow_version():
    """Without --nextflow-version, user workflows default to 24.04.4: the error says so."""
    result, job_cls = invoke_run(['--environment-variable', 'NXF_SYNTAX_PARSER=v2'])
    assert result.exit_code != 0
    message = str(result.exception)
    assert 'Nextflow 24.04.4 is the default because --nextflow-version was not set' in message
    assert 'Use one of these Nextflow versions: 25.04.8, 25.10.4, 26.04.6.' in message
    job_cls.assert_not_called()


def test_run_azure_is_rejected():
    result, job_cls = invoke_run(['--execution-platform', 'azure',
                                  '--environment-variable', 'NXF_SYNTAX_PARSER=v2'])
    assert result.exit_code != 0
    assert 'azure execution platform only supports Nextflow 22.11.1-edge' in str(result.exception)
    job_cls.assert_not_called()


def test_run_platform_workflow_is_rejected():
    result, job_cls = invoke_run(['--nextflow-version', '25.10.4',
                                  '--environment-variable', 'NXF_SYNTAX_PARSER=v2'], is_module=True)
    assert result.exit_code != 0
    assert "can't be used with Platform Workflows" in str(result.exception)
    job_cls.assert_not_called()


def test_run_non_nextflow_workflow_is_rejected():
    result, job_cls = invoke_run(['--environment-variable', 'NXF_SYNTAX_PARSER=v2'], workflow_type='docker')
    assert result.exit_code != 0
    assert 'only supported for Nextflow workflows' in str(result.exception)
    job_cls.assert_not_called()


@pytest.mark.parametrize('nextflow_version', ['26.04.6', 'latest'])
def test_run_uses_versions_from_api(nextflow_version):
    """26.04.6 isn't hard-coded in the CLI: it is accepted because the API returns it."""
    result, job_cls = invoke_run(['--nextflow-version', nextflow_version,
                                  '--environment-variable', 'NXF_SYNTAX_PARSER=v2'])
    assert result.exit_code == 0, result.output
    send_kwargs = job_cls.return_value.send_job.call_args.kwargs
    assert send_kwargs['nextflow_version'] == '26.04.6'
    assert send_kwargs['nextflow_versions'].from_api


def test_run_unsupported_version_lists_api_versions():
    result, job_cls = invoke_run(['--nextflow-version', '99.0.0'])
    assert result.exit_code != 0
    # Rich styles the error box in CI: drop the styles, then unwrap the box
    output = ' '.join(click.unstyle(result.output).replace('│', ' ').split())
    assert ("Unsupported Nextflow version '99.0.0' for AWS execution platform. Supported versions "
            "are: 22.10.8, 24.04.4, 25.04.8, 25.10.4, 26.04.6, or 'latest'.") in output
    job_cls.return_value.send_job.assert_not_called()


def test_run_wdl_does_not_fetch_nextflow_versions():
    """WDL jobs run on Cromwell: Lifebit Platform's Nextflow versions don't apply."""
    with mock.patch('cloudos_cli.jobs.cli.Cloudos') as cloudos_cls, \
            mock.patch('cloudos_cli.jobs.cli.jb.Job') as job_cls, \
            mock.patch('cloudos_cli.jobs.cli.Queue'):
        cloudos = cloudos_cls.return_value
        cloudos.detect_workflow.return_value = 'wdl'
        cloudos.is_module.return_value = False
        cloudos.get_cromwell_status.return_value.content = (
            b'{"status": "Running", "_id": "cromwell1"}')
        job_cls.return_value.send_job.return_value = 'job123'
        job_cls.return_value.get_job_status.return_value.content = (
            b'{"status": "initializing"}')
        result = CliRunner().invoke(run, BASE_ARGS + ['--wdl-mainfile', 'main.wdl'])
    assert result.exit_code == 0, result.output
    cloudos.get_nextflow_versions.assert_not_called()
    assert job_cls.return_value.send_job.call_args.kwargs['nextflow_versions'] is None


def test_run_latest_on_azure_uses_azure_version():
    result, job_cls = invoke_run(['--execution-platform', 'azure', '--nextflow-version', 'latest'])
    assert result.exit_code == 0, result.output
    assert job_cls.return_value.send_job.call_args.kwargs['nextflow_version'] == '22.11.1-edge'


@pytest.mark.parametrize('error', [requests.exceptions.ConnectionError('refused'),
                                   ValueError('the response has no Nextflow versions')])
def test_run_falls_back_to_built_in_versions(error):
    """When the versions can't be fetched, the CLI warns and uses its built-in list."""
    result, job_cls = invoke_run(['--nextflow-version', 'latest'], versions_side_effect=error)
    assert result.exit_code == 0, result.output
    assert 'could not get the supported Nextflow versions from Lifebit Platform' in result.output
    send_kwargs = job_cls.return_value.send_job.call_args.kwargs
    assert send_kwargs['nextflow_version'] == '26.04.6'
    assert not send_kwargs['nextflow_versions'].from_api


def test_run_platform_workflow_latest_uses_fixed_version():
    """Platform Workflows keep their fixed version, and the output says why."""
    result, job_cls = invoke_run(['--nextflow-version', 'latest'], is_module=True)
    assert result.exit_code == 0, result.output
    assert 'Platform Workflows only work with Nextflow version 22.10.8' in result.output
    assert job_cls.return_value.send_job.call_args.kwargs['nextflow_version'] == '22.10.8'


@pytest.mark.parametrize('command', ['clone', 'resume'])
@pytest.mark.parametrize('nextflow_version', ['26.04.6', 'latest', '99.0.0'])
def test_clone_resume_accept_any_nextflow_version(command, nextflow_version):
    """The version is checked against the API by the SDK, not by a fixed list of choices."""
    with mock.patch('cloudos_cli.jobs.cli.jb.Job') as job_cls:
        job_cls.return_value.clone_or_resume_job.return_value = 'job456'
        job_cls.return_value.get_job_status.return_value.content = b'{"status": "initializing"}'
        result = CliRunner().invoke(job, [command, '--apikey', 'xxx', '--workspace-id', 'ws',
                                          '--job-id', 'job123', '--nextflow-version', nextflow_version])
    assert result.exit_code == 0, result.output
    assert job_cls.return_value.clone_or_resume_job.call_args.kwargs['nextflow_version'] == nextflow_version


@pytest.mark.parametrize('command', ['clone', 'resume'])
def test_clone_resume_pass_environment_variable(command):
    with mock.patch('cloudos_cli.jobs.cli.jb.Job') as job_cls:
        job_cls.return_value.clone_or_resume_job.return_value = 'job456'
        job_cls.return_value.get_job_status.return_value.content = b'{"status": "initializing"}'
        result = CliRunner().invoke(job, [command, '--apikey', 'xxx', '--workspace-id', 'ws',
                                          '--job-id', 'job123',
                                          '--environment-variable', 'NXF_SYNTAX_PARSER=v2'])
    assert result.exit_code == 0, result.output
    clone_kwargs = job_cls.return_value.clone_or_resume_job.call_args.kwargs
    assert clone_kwargs['environment_variable'] == ('NXF_SYNTAX_PARSER=v2',)
    assert clone_kwargs['mode'] == command
