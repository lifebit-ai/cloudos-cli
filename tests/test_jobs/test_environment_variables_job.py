"""pytest for Nextflow runtime environment variables (e.g. NXF_SYNTAX_PARSER) in the Python SDK.

Covers Job.send_job (LP-112225) and Job.clone_or_resume_job: the variables are sent as
'environmentVariables' in the job payload, and invalid ones raise a clear error without
submitting the job.
"""
import json
import mock
import pytest
import responses
import rich_click as click
from cloudos_cli.jobs import Job
from tests.functions_for_pytest import load_json_file

APIKEY = 'vnoiweur89u2ongs'
CLOUDOS_URL = 'http://cloudos.lifebit.ai'
WORKSPACE_ID = 'lv89ufc838sdig'
PROJECT_ID = '6054754029b82f0112762b9c'
WORKFLOW_ID = '60b0ca54303ee601a69b42d1'
SOURCE_JOB_ID = '616ee9681b866a01d69fa1cd'
JOB_CONFIG = 'cloudos_cli/examples/rnatoy.config'
JOBS_URL = f'{CLOUDOS_URL}/api/v2/jobs?teamId={WORKSPACE_ID}'
PAYLOAD_URL = f'{CLOUDOS_URL}/api/v1/jobs/{SOURCE_JOB_ID}/request-payload?teamId={WORKSPACE_ID}'
JOB_URL = f'{CLOUDOS_URL}/api/v1/jobs/{SOURCE_JOB_ID}?teamId={WORKSPACE_ID}'
JOB_PAYLOAD_INPUT = 'tests/test_data/job_request_payload.json'
JOB_DETAILS_INPUT = 'tests/test_data/get_job_details.json'
SEND_JOB_RESPONSE = 'tests/test_data/send_job.json'
CLONE_RESPONSE_INPUT = 'tests/test_data/clone_job_response.json'
NEXTFLOW_VERSIONS_INPUT = 'tests/test_data/nextflow_versions_{}.json'


def make_job():
    """Job with explicit project and workflow ids, so no lookups are made."""
    return Job(cloudos_url=CLOUDOS_URL, apikey=APIKEY, cromwell_token=None,
               workspace_id=WORKSPACE_ID, project_name=None, workflow_name=None,
               project_id=PROJECT_ID, workflow_id=WORKFLOW_ID)


def sent_payload():
    """The JSON body of the job POST request."""
    posts = [call for call in responses.calls if call.request.method == 'POST']
    assert len(posts) == 1
    return json.loads(posts[0].request.body)


def add_nextflow_versions(execution_platform='aws'):
    """Register GET /api/v1/jobs/nextflow/versions with the PROD response of the platform."""
    responses.add(responses.GET,
                  url=(f'{CLOUDOS_URL}/api/v1/jobs/nextflow/versions'
                       f'?executionPlatform={execution_platform}&teamId={WORKSPACE_ID}'),
                  body=load_json_file(NEXTFLOW_VERSIONS_INPUT.format(execution_platform)),
                  status=200)


def posts():
    """The POST requests made (job submissions)."""
    return [call for call in responses.calls if call.request.method == 'POST']


def add_job_post(body_file=SEND_JOB_RESPONSE):
    responses.add(responses.POST, url=JOBS_URL, body=load_json_file(body_file), status=200)


def add_source_job(payload_overrides=None, workflow_group='user'):
    """Register the source job: its request payload and its details (workflow group)."""
    payload = json.loads(load_json_file(JOB_PAYLOAD_INPUT))
    payload.update(payload_overrides or {})
    details = json.loads(load_json_file(JOB_DETAILS_INPUT))
    details['workflow']['group'] = workflow_group
    responses.add(responses.GET, url=PAYLOAD_URL, body=json.dumps(payload), status=200)
    responses.add(responses.GET, url=JOB_URL, body=json.dumps(details), status=200)
    add_nextflow_versions(payload.get('executionPlatform', 'aws'))


# --- send_job ---------------------------------------------------------------

@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('value', ['v1', 'v2'])
def test_send_job_with_syntax_parser(value):
    """A supported variable on a supported version is sent as environmentVariables."""
    add_nextflow_versions()
    add_job_post()
    make_job().send_job(job_config=JOB_CONFIG, nextflow_version='25.10.4',
                        environment_variable=(f'NXF_SYNTAX_PARSER={value}',))
    assert sent_payload()['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': value}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_send_job_with_syntax_parser_on_nextflow_26():
    """Nextflow 26.04.6, returned by the API, accepts the variable."""
    add_nextflow_versions()
    add_job_post()
    make_job().send_job(job_config=JOB_CONFIG, nextflow_version='26.04.6',
                        environment_variable=('NXF_SYNTAX_PARSER=v2',))
    payload = sent_payload()
    assert payload['nextflowVersion'] == '26.04.6'
    assert payload['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_send_job_with_variable_falls_back_when_versions_api_fails(capsys):
    """If the versions endpoint fails, the built-in allowlist is used and the job is sent."""
    responses.add(responses.GET,
                  url=(f'{CLOUDOS_URL}/api/v1/jobs/nextflow/versions'
                       f'?executionPlatform=aws&teamId={WORKSPACE_ID}'),
                  json={'message': 'Not found'}, status=404)
    add_job_post()
    make_job().send_job(job_config=JOB_CONFIG, nextflow_version='26.04.6',
                        environment_variable=('NXF_SYNTAX_PARSER=v2',))
    assert sent_payload()['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]
    assert 'could not get the supported Nextflow versions' in capsys.readouterr().out


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_send_job_without_environment_variables_has_no_field():
    """Jobs without environment variables don't send the field (unchanged payload)."""
    add_job_post()
    make_job().send_job(job_config=JOB_CONFIG, nextflow_version='25.10.4')
    assert 'environmentVariables' not in sent_payload()


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('env_var, nextflow_version, error', [
    ('NXF_SYNTAX_PARSER=v2', '24.04.4', 'is not supported by Nextflow 24.04.4'),
    ('NXF_OTHER=v2', '25.10.4', "'NXF_OTHER' is not supported"),
    ('NXF_SYNTAX_PARSER=v3', '25.10.4', 'Allowed values: v1, v2'),
])
def test_send_job_rejects_without_submitting(env_var, nextflow_version, error):
    """Unsupported version, name or value raise a clear error and nothing is submitted."""
    add_nextflow_versions()
    with pytest.raises(ValueError, match=error):
        make_job().send_job(job_config=JOB_CONFIG, nextflow_version=nextflow_version,
                            environment_variable=(env_var,))
    assert not posts()


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('kwargs, error', [
    ({'is_module': True}, "can't be used with Lifebit Platform Workflows"),
    ({'execution_platform': 'azure'}, 'azure execution platform only supports Nextflow 22.11.1-edge'),
    ({'execution_platform': 'hpc'}, 'hpc execution platform only supports Nextflow 22.10.8'),
])
def test_send_job_rejects_unsupported_target_even_with_recent_version(kwargs, error):
    """Platform Workflows, Azure and HPC are rejected in the SDK too, whatever version is passed."""
    add_nextflow_versions(kwargs.get('execution_platform', 'aws'))
    with pytest.raises(ValueError, match=error):
        make_job().send_job(job_config=JOB_CONFIG, nextflow_version='25.10.4',
                            environment_variable=('NXF_SYNTAX_PARSER=v2',), **kwargs)
    assert not posts()


# --- clone / resume ---------------------------------------------------------

@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_keeps_original_environment_variables():
    """Cloning without overrides keeps the variables of the original job, as strings."""
    add_source_job({'nextflowVersion': '25.10.4',
                    'environmentVariables': [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]})
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone')
    assert sent_payload()['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('mode', ['clone', 'resume'])
def test_clone_resume_override_environment_variable(mode):
    """An override replaces the original value."""
    add_source_job({'nextflowVersion': '25.10.4',
                    'environmentVariables': [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v1'}]})
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode=mode,
                                   environment_variable=('NXF_SYNTAX_PARSER=v2',))
    assert sent_payload()['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_adds_environment_variable_with_new_version():
    """A variable can be added together with a compatible --nextflow-version."""
    add_source_job()  # original job: Nextflow 22.10.8, no variables
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone', nextflow_version='25.04.8',
                                   environment_variable=('NXF_SYNTAX_PARSER=v2',))
    payload = sent_payload()
    assert payload['nextflowVersion'] == '25.04.8'
    assert payload['environmentVariables'] == [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_rejects_variable_on_original_old_version():
    """Adding a variable to a job that ran on an unsupported version fails without submitting."""
    add_source_job()  # original job: Nextflow 22.10.8
    with pytest.raises(ValueError, match='not supported by Nextflow 22.10.8'):
        make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone',
                                       environment_variable=('NXF_SYNTAX_PARSER=v2',))
    assert not [call for call in responses.calls if call.request.method == 'POST']


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_rejects_inherited_variable_on_downgraded_version():
    """Downgrading the version of a job that has a variable fails without submitting."""
    add_source_job({'nextflowVersion': '25.10.4',
                    'environmentVariables': [{'name': 'NXF_SYNTAX_PARSER', 'value': 'v2'}]})
    with pytest.raises(ValueError, match='not supported by Nextflow 24.04.4'):
        make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone', nextflow_version='24.04.4')
    assert not [call for call in responses.calls if call.request.method == 'POST']


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_rejects_variable_on_azure_job_with_recent_version():
    """An Azure job can't get the variable, even with a recent version override."""
    add_source_job({'executionPlatform': 'azure', 'nextflowVersion': '22.11.1-edge'})
    with pytest.raises(ValueError, match='azure execution platform only supports Nextflow 22.11.1-edge'):
        make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone', nextflow_version='25.10.4',
                                       environment_variable=('NXF_SYNTAX_PARSER=v2',))
    assert not [call for call in responses.calls if call.request.method == 'POST']


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('mode', ['clone', 'resume'])
@pytest.mark.parametrize('nextflow_version', ['latest', '26.04.6'])
def test_clone_resume_with_latest_uses_newest_api_version(mode, nextflow_version):
    """'latest' is resolved to the newest version the API returns before the job is sent."""
    add_source_job()  # original job: Nextflow 22.10.8
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode=mode,
                                   nextflow_version=nextflow_version)
    assert sent_payload()['nextflowVersion'] == '26.04.6'


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('mode', ['clone', 'resume'])
def test_clone_resume_platform_workflow_keeps_fixed_version(mode, capsys):
    """A Platform Workflow job keeps 22.10.8 with 'latest', as in 'job run'."""
    add_source_job(workflow_group='drug-discovery')  # original job: Nextflow 22.10.8
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode=mode, nextflow_version='latest')
    assert sent_payload()['nextflowVersion'] == '22.10.8'
    assert 'Platform Workflows only work with Nextflow version 22.10.8' in capsys.readouterr().out


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_platform_workflow_rejects_environment_variable():
    """Environment variables can't be added to a Platform Workflow job, as in 'job run'."""
    add_source_job(workflow_group='drug-discovery')
    with pytest.raises(ValueError, match="can't be used with Lifebit Platform Workflows"):
        make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone',
                                       environment_variable=('NXF_SYNTAX_PARSER=v2',))
    assert not posts()


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
def test_clone_rejects_unsupported_nextflow_version():
    """A version the API doesn't list fails without submitting, listing the supported ones."""
    add_source_job()
    with pytest.raises(click.BadParameter, match='Supported versions are: 22.10.8, 24.04.4, '
                                                 '25.04.8, 25.10.4, 26.04.6'):
        make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone',
                                       nextflow_version='99.0.0')
    assert not posts()


@mock.patch('cloudos_cli.clos', mock.MagicMock())
def test_clone_malformed_variable_fails_before_any_request():
    """A malformed override fails before the original job is fetched."""
    with responses.RequestsMock() as rsps:
        with pytest.raises(ValueError, match='Use the form NAME=VALUE'):
            make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode='clone',
                                           environment_variable=('NXF_SYNTAX_PARSER',))
        assert len(rsps.calls) == 0


def test_fix_boolean_strings_keeps_environment_variable_values():
    """'true'/'false' values of environment variables must stay strings."""
    payload = {'resumable': 'true', 'environmentVariables': [{'name': 'SOME_FLAG', 'value': 'true'}]}
    fixed = make_job().fix_boolean_strings(payload)
    assert fixed['resumable'] is True
    assert fixed['environmentVariables'] == [{'name': 'SOME_FLAG', 'value': 'true'}]


@mock.patch('cloudos_cli.clos', mock.MagicMock())
@responses.activate
@pytest.mark.parametrize('mode', ['clone', 'resume'])
@pytest.mark.parametrize('nextflow_version', ['latest', '22.11.1-edge', '26.04.6'])
def test_clone_resume_azure_job_uses_its_only_version(mode, nextflow_version, capsys):
    """An Azure job always gets 22.11.1-edge: 'latest' resolves to it, an AWS version
    switches to it with a warning."""
    add_source_job({'executionPlatform': 'azure', 'nextflowVersion': '22.11.1-edge'})
    add_job_post(CLONE_RESPONSE_INPUT)
    make_job().clone_or_resume_job(source_job_id=SOURCE_JOB_ID, mode=mode,
                                   nextflow_version=nextflow_version)
    assert sent_payload()['nextflowVersion'] == '22.11.1-edge'
    warning = "Nextflow version '26.04.6' is not supported for Azure"
    assert (warning in capsys.readouterr().out) == (nextflow_version == '26.04.6')
