"""
This is the main class to create jobs.
"""

from dataclasses import dataclass
from typing import Union
import json
from cloudos_cli.clos import Cloudos
from cloudos_cli.utils.errors import BadRequestException
from cloudos_cli.utils.requests import retry_requests_post, retry_requests_get, retry_requests_delete
from pathlib import Path, PurePosixPath
from urllib.parse import urlparse
import base64
import re
from cloudos_cli.utils.array_job import classify_pattern, get_file_or_folder_id, extract_project
from cloudos_cli.utils.environment_variables import (
    parse_environment_variables,
    merge_environment_variables,
    validate_environment_variables
)
from cloudos_cli.utils.nextflow_version import fetch_nextflow_versions, resolve_nextflow_version
from cloudos_cli.constants import PLATFORM_WORKFLOW_GROUPS
import os
import click
from datetime import datetime


@dataclass
class Job(Cloudos):
    """Class to store and operate jobs.

    Parameters
    ----------
    cloudos_url : string
        The Lifebit Platform service url.
    apikey : string
        Your Lifebit Platform API key.
    cromwell_token : string
        Cromwell server token.
    workspace_id : string
        The specific Cloudos workspace id.
    project_name : string
        The name of a Lifebit Platform project.
    workflow_name : string
        The name of a Lifebit Platform workflow or pipeline.
    verify: [bool|string]
        Whether to use SSL verification or not. Alternatively, if
        a string is passed, it will be interpreted as the path to
        the SSL certificate file.
    mainfile : string
        The name of the mainFile used by the workflow. Required for WDL pipelines as different
        mainFiles could be loaded for a single pipeline.
    importsfile : string
        The name of the importsFile used by the workflow. Optional and only used for WDL pipelines
        as different importsFiles could be loaded for a single pipeline.
    repository_platform : string
        The name of the repository platform of the workflow.
    project_id : string
        The Lifebit Platform project id for a given project name.
    workflow_id : string
        The Lifebit Platform workflow id for a given workflow_name.
    """
    workspace_id: str
    project_name: str
    workflow_name: str
    last: bool = False
    verify: Union[bool, str] = True
    mainfile: str = None
    importsfile: str = None
    repository_platform: str = 'github'
    project_id: str = None
    workflow_id: str = None

    @property
    def project_id(self) -> str:
        return self._project_id

    @project_id.setter
    def project_id(self, v) -> None:
        if isinstance(v, property):
            # Fetch the value as not defined by user.
            self._project_id = self.fetch_cloudos_id(
                self.apikey,
                self.cloudos_url,
                'projects',
                self.workspace_id,
                self.project_name,
                verify=self.verify)
        else:
            # Let the user define the value.
            self._project_id = v

    @property
    def workflow_id(self) -> str:
        return self._workflow_id

    @workflow_id.setter
    def workflow_id(self, v) -> None:
        if isinstance(v, property):
            # Fetch the value as not defined by user.
            self._workflow_id = self.fetch_cloudos_id(
                self.apikey,
                self.cloudos_url,
                'workflows',
                self.workspace_id,
                self.workflow_name,
                self.mainfile,
                self.importsfile,
                self.repository_platform,
                self.verify)
        else:
            # Let the user define the value.
            self._workflow_id = v

    def fetch_cloudos_id(self,
                         apikey,
                         cloudos_url,
                         resource,
                         workspace_id,
                         name,
                         mainfile=None,
                         importsfile=None,
                         repository_platform='github',
                         verify=True):
        """Fetch the cloudos id for a given name.

        Parameters
        ----------
        apikey : string
            Your Lifebit Platform API key
        cloudos_url : string
            The Lifebit Platform service url.
        resource : string
            The resource you want to fetch from. E.g.: projects.
        workspace_id : string
            The specific Cloudos workspace id.
        name : string
            The name of a Lifebit Platform resource element.
        mainfile : string
            The name of the mainFile used by the workflow. Only used when resource == 'workflows'.
            Required for WDL pipelines as different mainFiles could be loaded for a single
            pipeline.
        importsfile : string
            The name of the importsFile used by the workflow. Optional and only used for WDL pipelines
            as different importsFiles could be loaded for a single pipeline.
        repository_platform : string
            The name of the repository platform of the workflow resides.
        verify: [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file.

        Returns
        -------
        project_id : string
            The Lifebit Platform project id for a given project name.
        """
        allowed_resources = ['projects', 'workflows']
        if resource not in allowed_resources:
            raise ValueError('Your specified resource is not supported. ' +
                             f'Use one of the following: {allowed_resources}')
        if resource == 'workflows':
            content = self.get_workflow_content(workspace_id, name, verify=verify, last=self.last)
            for element in content["workflows"]:
                if (element["name"] == name and element["workflowType"] == "docker" and
                        not element["archived"]["status"]):
                    return element["_id"]  # no mainfile or importsfile
                if (element["name"] == name and
                        element["repository"]["platform"] == repository_platform and
                        not element["archived"]["status"]):
                    if mainfile is None:
                        return element["_id"]
                    elif element["mainFile"] == mainfile:
                        if importsfile is None and "importsFile" not in element.keys():
                            return element["_id"]
                        elif "importsFile" in element.keys() and element["importsFile"] == importsfile:
                            return element["_id"]
        elif resource == 'projects':
            return self.get_project_id_from_name(workspace_id, self.project_name, verify=verify)
        if mainfile is not None:
            raise ValueError(f'A workflow named \'{name}\' with a mainFile \'{mainfile}\'' +
                             f' and an importsFile \'{importsfile}\' was not found')
        else:
            raise ValueError(f'No {name} element in {resource} was found')

    @staticmethod
    def strip_inline_comment(line):
        """Remove a trailing '//' or '#' comment from a job config line.

        Only comments preceded by whitespace are removed, so that values
        containing these characters, such as 's3://bucket/key', are preserved.

        Parameters
        ----------
        line : string
            A single raw line from a job config file.

        Returns
        -------
        string
            The line with any trailing comment removed.
        """
        return re.sub(r'\s+(?://|#).*$', '', line)

    @staticmethod
    def list_literal_warning(p_name, p_value):
        """Build a warning for a value that looks like a list but is sent as text.

        A '[a, b]' literal in a job config file is not expanded into a Nextflow
        list: every job config value is sent as text. Users coming from real
        nextflow.config files expect the expansion, so warn and show the value
        the pipeline actually receives.

        Parameters
        ----------
        p_name : string
            The parameter name.
        p_value : string
            The parameter value, as it will be sent.

        Returns
        -------
        string or None
            The warning message, or None if the value is not a list literal.
        """
        if not (p_value.startswith('[') and p_value.endswith(']')):
            return None
        elements = [e for e in p_value[1:-1].split(',') if len(e) > 0]
        element_noun = 'element' if len(elements) == 1 else 'elements'
        listed = ', '.join(f"'{e}'" for e in elements) if elements else 'nothing'
        return (f"Warning: parameter '{p_name}' looks like a list of "
                f"{len(elements)} {element_noun} ({listed}), but every "
                '--job-config value is sent as text.\n'
                f"\tThe pipeline will receive the string --{p_name} '{p_value}', "
                'not a Nextflow list of '
                f'{len(elements)} {element_noun}.\n'
                "\tTo pass a real list, define it in the pipeline's own "
                'nextflow.config, or use --params-file with a JSON or YAML file.')

    @staticmethod
    def parse_job_config_params(job_config, workflow_type='nextflow'):
        """Parse a job config file into a list of (name, value) parameter pairs.

        The job config file is a list of parameters, equivalent to repeating
        '--parameter name=value' on the command line. Every value is sent as
        text, exactly as when launching Nextflow from the command line, so a
        literal such as "['a', 'b']" is passed through as a string. Values
        spanning several lines and nested blocks cannot be represented.

        Parameters
        ----------
        job_config : string
            Path to the job config file.
        workflow_type : string
            The type of workflow to run. Quotes are kept for 'wdl' workflows.

        Returns
        -------
        list
            A list of (name, value) tuples, in file order.

        Raises
        ------
        ValueError
            If the file has no 'params' block, if the block is opened and closed
            on the same line, or if a line inside the block is not a
            'name = value' pair, has a value spanning several lines, or has no
            value at all. Every message reports the offending line, and all but
            the missing block report its line number.

        Notes
        -----
        A value that looks like a list is parsed and returned, but prints a
        warning first, since it is sent as text rather than as a Nextflow list.
        The warning is skipped for 'wdl' workflows.
        """
        parsed = []
        with open(job_config, 'r') as p:
            reading = False
            found_params_block = False
            for line_no, p_l in enumerate(p, start=1):
                if re.match(r'^\s*params\s*\{', p_l, re.IGNORECASE):
                    found_params_block = True
                    reading = True
                    remainder = Job.strip_inline_comment(p_l).split('{', 1)[1].strip()
                    if len(remainder) > 0 and remainder[0] not in ('/', '#'):
                        raise ValueError(
                            f'Could not parse line {line_no} of {job_config}: ' +
                            f'"{p_l.strip()}". The \'params\' block must span ' +
                            'several lines, with one \'name = value\' pair per ' +
                            'line.')
                    continue
                if not reading:
                    continue
                p_l_no_comment = Job.strip_inline_comment(p_l)
                if workflow_type == 'wdl':
                    p_l_strip = p_l_no_comment.strip().replace(' ', '')
                else:
                    p_l_strip = p_l_no_comment.strip().replace(
                        ' ', '').replace('\"', '').replace('\'', '')
                if len(p_l_strip) == 0:
                    continue
                elif p_l_strip[0] in ('/', '#', '*'):
                    continue
                elif p_l_strip == '}':
                    reading = False
                    continue
                p_list = p_l_strip.split('=')
                if len(p_list) < 2:
                    raise ValueError(
                        f'Could not parse line {line_no} of {job_config}: ' +
                        f'"{p_l.strip()}". Expected a \'name = value\' pair. ' +
                        'The job config file is a list of parameters, not a ' +
                        'Nextflow config: it cannot contain values spanning ' +
                        'several lines, nested blocks, or sections such as ' +
                        '\'process\' and \'profiles\'.')
                p_name = p_list[0]
                p_value = '='.join(p_list[1:])
                if p_value.count('[') > p_value.count(']'):
                    raise ValueError(
                        f'Could not parse line {line_no} of {job_config}: ' +
                        f'"{p_l.strip()}". Values spanning several lines are ' +
                        'not supported. Keep the value on a single line, ' +
                        'define it in the pipeline\'s own nextflow.config, ' +
                        'or pass it with --params-file using a JSON or YAML ' +
                        'file.')
                if len(p_value) == 0:
                    raise ValueError(
                        f'Could not parse line {line_no} of {job_config}: ' +
                        f'"{p_l.strip()}". Parameter \'{p_name}\' has no ' +
                        'value. Give it a value, or remove the line. A value ' +
                        'that starts with \'//\' or \'#\' must be quoted, ' +
                        'otherwise it is read as a comment.')
                if workflow_type != 'wdl':
                    warning = Job.list_literal_warning(p_name, p_value)
                    if warning is not None:
                        click.secho(warning, fg='yellow', bold=True)
                parsed.append((p_name, p_value))
        if not found_params_block:
            raise ValueError(
                f'No \'params\' block was found in {job_config}. ' +
                'The parameters must be listed inside a \'params { ... }\' ' +
                'block, one \'name = value\' pair per line. The ' +
                '\'params.name = value\' form is not supported.')
        return parsed

    def build_parameters_file_payload(self, params_file):
        """Build the parametersFile payload for a params file path."""
        if params_file is None:
            return None
        if isinstance(params_file, (list, tuple)):
            if len(params_file) != 1:
                raise ValueError('Please, provide a single file for --params-file.')
            params_file = params_file[0]
        allowed_ext = {'.json', '.yaml', '.yml'}

        if params_file.startswith('s3://'):
            parsed = urlparse(params_file)
            bucket = parsed.netloc
            s3_key = parsed.path.lstrip('/')
            if not bucket or not s3_key:
                raise ValueError('Invalid S3 URL. Please, provide a full s3://bucket/key path.')
            name = s3_key.rstrip('/').split('/')[-1]
            ext = os.path.splitext(name)[1].lower()
            if ext not in allowed_ext:
                raise ValueError('Please, provide a .json or .yaml file for --params-file.')
            return {
                "parametersFile": {
                    "dataItemEmbedded": {
                        "data": {
                            "name": name,
                            "s3BucketName": bucket,
                            "s3ObjectKey": s3_key
                        },
                        "type": "S3File"
                    }
                }
            }

        if params_file.startswith('az://'):
            parsed = urlparse(params_file)
            if parsed.query:
                raise ValueError('Azure URL with query parameters is not supported for --params-file.')

            host = parsed.netloc
            if not host.endswith('.blob.core.windows.net'):
                raise ValueError('Invalid Azure URL. Expected format: az://<account>.blob.core.windows.net/<container>/<blobName>')

            blob_storage_account_name = host[:-len('.blob.core.windows.net')]
            path_parts = parsed.path.lstrip('/').split('/', 1)
            if len(path_parts) != 2:
                raise ValueError('Invalid Azure URL. Expected format: az://<account>.blob.core.windows.net/<container>/<blobName>')

            blob_container_name, blob_name = path_parts
            blob_name = blob_name.rstrip('/')
            if not blob_storage_account_name or not blob_container_name or not blob_name:
                raise ValueError('Invalid Azure URL. Expected format: az://<account>.blob.core.windows.net/<container>/<blobName>')

            blob_leaf = blob_name.split('/')[-1]
            uuid_suffix_match = re.match(r'^(.*)_([0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12})$', blob_leaf)
            if uuid_suffix_match:
                name = uuid_suffix_match.group(1)
            else:
                name = blob_leaf

            ext = os.path.splitext(name)[1].lower()
            if ext not in allowed_ext:
                raise ValueError('Please, provide a .json or .yaml file for --params-file.')

            return {
                "parametersFile": {
                    "dataItemEmbedded": {
                        "data": {
                            "name": name,
                            "blobStorageAccountName": blob_storage_account_name,
                            "blobContainerName": blob_container_name,
                            "blobName": blob_name
                        },
                        "type": "AzureBlobFile"
                    }
                }
            }

        if not self.project_name:
            raise ValueError('Please, provide --project-name to resolve --params-file paths.')

        ext = os.path.splitext(params_file)[1].lower()
        if ext not in allowed_ext:
            raise ValueError('Please, provide a .json or .yaml file for --params-file.')

        normalized_path = params_file.lstrip('/')
        allowed_prefixes = ('Data', 'Analyses Results', 'Cohorts')
        if not normalized_path.startswith(allowed_prefixes):
            raise ValueError('Params file path must start with Data, Analyses Results, or Cohorts.')

        command_path = Path(normalized_path)
        command_dir = str(command_path.parent)
        command_name = command_path.name
        file_id = get_file_or_folder_id(
            self.cloudos_url,
            self.apikey,
            self.workspace_id,
            self.project_name,
            self.verify,
            command_dir,
            command_name,
            is_file=True
        )
        return {
            "parametersFile": {
                "dataItem": {
                    "kind": "File",
                    "item": f"{file_id}"
                }
            }
        }

    def convert_nextflow_to_json(self,
                                 job_config,
                                 params_file,
                                 parameter,
                                 array_parameter,
                                 array_file_header,
                                 is_module,
                                 example_parameters,
                                 git_commit,
                                 git_tag,
                                 git_branch,
                                 project_id,
                                 workflow_id,
                                 job_name,
                                 resumable,
                                 save_logs,
                                 batch,
                                 job_queue_id,
                                 nextflow_profile,
                                 nextflow_version,
                                 instance_type,
                                 instance_disk,
                                 execution_platform,
                                 hpc_id,
                                 workflow_type,
                                 cromwell_id,
                                 azure_worker_instance_type,
                                 azure_worker_instance_disk,
                                 azure_worker_instance_spot,
                                 cost_limit,
                                 use_mountpoints,
                                 accelerate_saving_results,
                                 docker_login,
                                 command,
                                 cpus,
                                 memory,
                                 environment_variable=None,
                                 nextflow_versions=None):
        """Converts a job config file into a json formatted dict.

        Parameters
        ----------
        job_config : string
            Path to a file with parameters scope.
        params_file : string
            S3 or File Explorer path to a JSON/YAML file with Nextflow parameters.
        parameter : tuple
            Tuple of strings indicating the parameters to pass to the pipeline call.
            They are in the following form: ('param1=param1val', 'param2=param2val', ...)
        array_parameter : tuple
            Tuple of strings indicating the parameters to pass to the pipeline call
            for array jobs. They are in the following form: ('param1=param1val', 'param2=param2val', ...)
        array_file_header : string
            The header of the file containing the array parameters. It is used to
            add the necessary column index for array file columns.
        is_module : bool
            Whether the job is a module or not. If True, the job will be
            submitted as a module.
        example_parameters : list
            A list of dicts, with the parameters required for the API request in JSON format.
            It is typically used to run curated pipelines using the already available
            example parameters.
        git_commit : string
            The git commit hash of the pipeline to use. Equivalent to -r
            option in Nextflow. If not specified, the last commit of the
            default branch will be used.
        git_tag : string
            The tag of the pipeline to use. If not specified, the last
            commit of the default branch will be used.
        git_branch : string
            The branch of the pipeline to use. If not specified, the last
            commit of the default branch will be used.
        project_id : string
            The Lifebit Platform project id for a given project name.
        workflow_id : string
            The Lifebit Platform workflow id for a given workflow_name.
        job_name : string.
            The name to assign to the job.
        resumable: bool
            Whether to create a resumable job or not.
        save_logs : bool
            Whether to save job logs or not.
        batch: bool
            Whether to create an AWS batch job or not.
        job_queue_id : string
            Job queue Id to use in the batch job.
        nextflow_profile: string
            A comma separated string with the profiles to be used.
        nextflow_version: string
            Nextflow version to use when executing the workflow in Lifebit Platform.
        instance_type : string
            Name of the instance type to be used for the job master node, for example for AWS EC2 c5.xlarge
        instance_disk : int
            The disk space of the master node instance, in GB.
        execution_platform : string ['aws'|'azure'|'hpc']
            The execution platform implemented in your Lifebit Platform.
        hpc_id : string
            The ID of your HPC in Lifebit Platform.
        workflow_type : str
            The type of workflow to run. It could be 'nextflow', 'wdl' or 'docker'.
        cromwell_id : str
            Cromwell server ID.
        azure_worker_instance_type: str
            The worker node instance type to be used in azure.
        azure_worker_instance_disk: int
            The disk size in GB for the worker node to be used in azure.
        azure_worker_instance_spot: bool
            Whether the azure worker nodes have to be spot instances or not.
        cost_limit : float
            Job cost limit. -1 means no cost limit.
        use_mountpoints : bool
            Whether to use or not AWS S3 mountpoint for quicker file staging.
        accelerate_saving_results : bool
            Whether to save results directly to cloud storage bypassing the master node.
        docker_login : bool
            Whether to use private docker images, provided the users have linked their docker.io accounts.
        command : string
            The command to run in bash jobs.
        cpus : int
            The number of CPUs to use for the bash jobs task's master node.
        memory : int
            The amount of memory, in GB, to use for the bash job task's master node.
        environment_variable : tuple, optional
            Nextflow runtime environment variables to export before `nextflow run`, in the
            form ('NXF_SYNTAX_PARSER=v2',). Only supported for Nextflow workflows.
        nextflow_versions : NextflowVersions, optional
            The Nextflow versions supported on the execution platform, used to check the
            environment variables. When None, the versions built into the CLI are used.

        Returns
        -------
        params : dict
            A JSON formatted dict.
        """
        environment_variables = parse_environment_variables(environment_variable)
        validate_environment_variables(environment_variables, nextflow_version,
                                       workflow_type=workflow_type,
                                       execution_platform=execution_platform,
                                       is_module=is_module,
                                       nextflow_versions=nextflow_versions)
        workflow_params = []
        if workflow_type == 'wdl':
            # This is required as non-resumable jobs fails always using WDL workflows.
            resumable = True
        if workflow_type == 'wdl' and job_config is None and len(parameter) == 0:
            raise ValueError('No --job-config or --parameter were provided. At least one of ' +
                             'these are required for WDL workflows.')
        if job_config is not None:
            p_prefix = "" if workflow_type == 'wdl' else "--"
            for p_name, p_value in Job.parse_job_config_params(job_config, workflow_type):
                workflow_params.append({"prefix": p_prefix,
                                        "name": p_name,
                                        "parameterKind": "textValue",
                                        "textValue": p_value})
            if len(workflow_params) == 0:
                raise ValueError(f'The {job_config} file did not contain any ' +
                                 'valid parameter')

        # array file specific parameters (from --array-parameter)
        if array_parameter is not None and len(array_parameter) > 0:
            ap_params = Job.split_array_file_params(array_parameter, workflow_type, array_file_header)
            workflow_params.extend(ap_params)
        elif array_file_header is not None and (array_parameter is None or len(array_parameter) == 0):
            raise ValueError('At least one array file column must be added to the parameters')

        # general parameters (from --parameter)
        if len(parameter) > 0:
            for p in parameter:
                p_split = p.split('=')
                if len(p_split) < 2:
                    raise ValueError('Please, specify -p / --parameter using a single \'=\' ' +
                                     'as spacer. E.g: input=value')
                p_name = p_split[0]
                p_value = '='.join(p_split[1:])
                if workflow_type == 'docker':
                    # will differentiate between text, data items and glob patterns
                    workflow_params.append(self.docker_workflow_param_processing(p, self.project_name))
                elif workflow_type == 'wdl':
                    param = {"prefix": "",
                             "name": p_name,
                             "parameterKind": "textValue",
                             "textValue": p_value}
                    workflow_params.append(param)
                else:
                    param = {"prefix": "--",
                             "name": p_name,
                             "parameterKind": "textValue",
                             "textValue": p_value}
                    workflow_params.append(param)
            if len(workflow_params) == 0:
                raise ValueError(f'The provided parameters "{parameter}" are not valid. ')
        if len(example_parameters) > 0:
            for example_param in example_parameters:
                workflow_params.append(example_param)
        params = {
            "parameters": workflow_params,
            "project": project_id,
            "workflow": workflow_id,
            "name": job_name,
            "resumable": resumable,
            "saveProcessLogs": save_logs,
            "executionPlatform": execution_platform,
            "hpc": hpc_id,
            "storageSizeInGb": instance_disk,
            "execution": {
                "computeCostLimit": cost_limit,
                "optim": "test"
            },
            "instanceType": instance_type,
            "usesFusionFileSystem": use_mountpoints,
            "accelerateSavingResults": accelerate_saving_results
        }
        params_file_payload = self.build_parameters_file_payload(params_file)
        if params_file_payload is not None:
            params.update(params_file_payload)
        if workflow_type != 'docker':
            params["nextflowVersion"] = nextflow_version
        if environment_variables:
            params["environmentVariables"] = environment_variables
        if execution_platform != 'hpc':
            params['masterInstance'] = {
                "requestedInstance": {
                    "type": instance_type
                }
            }
            params['batch'] = {
                "enabled": batch
            }
        if job_queue_id is not None:
            params['batch'] = {
                "dockerLogin": docker_login,
                "enabled": batch,
                "jobQueue": job_queue_id
            }
        if execution_platform == 'azure' and not is_module:
            params['azureBatch'] = {
                "vmType": azure_worker_instance_type,
                "spot": azure_worker_instance_spot,
                "diskSizeInGb": azure_worker_instance_disk
            }
        if workflow_type == 'docker':
            params = params | command  # add command to params as dict (python 3.9+)
            params["resourceRequirements"] = {
                "cpu": cpus,
                "ram": memory
            }
        if workflow_type == 'wdl':
            params['cromwellCloudResources'] = cromwell_id
        git_flag = [x is not None for x in [git_tag, git_commit, git_branch]]
        if sum(git_flag) > 1:
            raise ValueError('Please, specify none or only one of --git-tag, ' +
                             '--git-branch or --git-commit options.')
        elif sum(git_flag) == 1:
            revision_type = 'tag' if git_tag is not None else 'commit' if git_commit is not None else 'branch'
            params['revision'] = {
                "revisionType": revision_type,
                "tag": git_tag,
                "commit": git_commit,
                "branch": git_branch
            }
        if nextflow_profile is not None:
            params['profile'] = nextflow_profile
        return params

    def send_job(self,
                 job_config=None,
                 params_file=None,
                 parameter=(),
                 array_parameter=(),
                 array_file_header=None,
                 is_module=False,
                 example_parameters=[],
                 git_commit=None,
                 git_tag=None,
                 git_branch=None,
                 job_name='new_job',
                 resumable=False,
                 save_logs=True,
                 batch=True,
                 job_queue_id=None,
                 nextflow_profile=None,
                 nextflow_version='22.10.8',
                 instance_type='c5.xlarge',
                 instance_disk=500,
                 execution_platform='aws',
                 hpc_id=None,
                 workflow_type='nextflow',
                 cromwell_id=None,
                 azure_worker_instance_type='Standard_D4as_v4',
                 azure_worker_instance_disk=100,
                 azure_worker_instance_spot=False,
                 cost_limit=30.0,
                 use_mountpoints=False,
                 accelerate_saving_results=False,
                 docker_login=False,
                 verify=True,
                 command=None,
                 cpus=1,
                 memory=4,
                 environment_variable=(),
                 nextflow_versions=None):
        """Send a job to Lifebit Platform.

        Parameters
        ----------
        job_config : string
            Path to a file with parameters scope.
        params_file : string
            S3 or File Explorer path to a JSON/YAML file with Nextflow parameters.
        parameter : tuple
            Tuple of strings indicating the parameters to pass to the pipeline call.
            They are in the following form: ('param1=param1val', 'param2=param2val', ...)
        array_parameter : tuple
            Tuple of strings indicating the parameters to pass to the pipeline call
            for array jobs. They are in the following form: ('param1=param1val', 'param2=param2val', ...)
        array_file_header : string
            The header of the file containing the array parameters. It is used to
            add the necessary column index for array file columns.
        example_parameters : list
            A list of dicts, with the parameters required for the API request in JSON format.
            It is typically used to run curated pipelines using the already available
            example parameters.
        git_commit : string
            The git commit hash of the pipeline to use. Equivalent to -r
            option in Nextflow. If not specified, the last commit of the
            default branch will be used.
        git_tag : string
            The tag of the pipeline to use. If not specified, the last
            commit of the default branch will be used.
        git_branch : string
            The branch of the pipeline to use. If not specified, the last
            commit of the default branch will be used.
        job_name : string
            The name to assign to the job.
        resumable : bool
            Whether to create a resumable job or not.
        save_logs : bool
            Whether to save job logs or not.
        batch: bool
            Whether to create an AWS batch job or not.
        job_queue_id : string
            Job queue Id to use in the batch job.
        nextflow_profile: string
            A comma separated string with the profiles to be used.
        nextflow_version: string
            Nextflow version to use when executing the workflow in Lifebit Platform.
        instance_type : string
            Name of the instance type to be used for the job master node, for example for AWS EC2 c5.xlarge
        instance_disk : int
            The disk space of the master node instance, in GB.
        execution_platform : string ['aws'|'azure'|'hpc']
            The execution platform implemented in your Lifebit Platform.
        hpc_id : string
            The ID of your HPC in Lifebit Platform.
        workflow_type : str
            The type of workflow to run. It could be 'nextflow', 'wdl' or 'docker'.
        cromwell_id : str
            Cromwell server ID.
        azure_worker_instance_type: str
            The worker node instance type to be used in azure.
        azure_worker_instance_disk: int
            The disk size in GB for the worker node to be used in azure.
        azure_worker_instance_spot: bool
            Whether the azure worker nodes have to be spot instances or not.
        cost_limit : float
            Job cost limit. -1 means no cost limit.
        use_mountpoints : bool
            Whether to use or not AWS S3 mountpoint for quicker file staging.
        accelerate_saving_results : bool
            Whether to save results directly to cloud storage bypassing the master node.
        docker_login : bool
            Whether to use private docker images, provided the users have linked their docker.io accounts.
        verify : [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file.
        command : string
            The command to run in bash jobs.
        cpus : int
            The number of CPUs to use for the bash jobs task's master node.
        memory : int
            The amount of memory, in GB, to use for the bash job task's master node.
        environment_variable : tuple, optional
            Nextflow runtime environment variables to export before `nextflow run`, in the
            form ('NXF_SYNTAX_PARSER=v2',). Only supported for Nextflow workflows. Each name
            must be supported for the selected nextflow_version, otherwise a ValueError is
            raised and the job is not submitted.
        nextflow_versions : NextflowVersions, optional
            The Nextflow versions supported on the execution platform, as returned by
            cloudos_cli.utils.nextflow_version.fetch_nextflow_versions. When None and
            environment variables are given, they are fetched from Lifebit Platform.

        Returns
        -------
        j_id : string
            The Lifebit Platform job id of the job just launched.
        """
        apikey = self.apikey
        cloudos_url = self.cloudos_url
        workspace_id = self.workspace_id
        workflow_id = self.workflow_id
        project_id = self.project_id
        # Prepare api request for Lifebit Platform to run a job
        headers = {
            "Content-type": "application/json",
            "apikey": apikey
        }
        if (environment_variable and nextflow_versions is None and workflow_type == 'nextflow'
                and not is_module):
            nextflow_versions = fetch_nextflow_versions(self, workspace_id=workspace_id,
                                                        execution_platform=execution_platform,
                                                        verify=verify)
        params = self.convert_nextflow_to_json(job_config,
                                               params_file,
                                               parameter,
                                               array_parameter,
                                               array_file_header,
                                               is_module,
                                               example_parameters,
                                               git_commit,
                                               git_tag,
                                               git_branch,
                                               project_id,
                                               workflow_id,
                                               job_name,
                                               resumable,
                                               save_logs,
                                               batch,
                                               job_queue_id,
                                               nextflow_profile,
                                               nextflow_version,
                                               instance_type,
                                               instance_disk,
                                               execution_platform,
                                               hpc_id,
                                               workflow_type,
                                               cromwell_id,
                                               azure_worker_instance_type,
                                               azure_worker_instance_disk,
                                               azure_worker_instance_spot,
                                               cost_limit,
                                               use_mountpoints,
                                               accelerate_saving_results,
                                               docker_login,
                                               command=command,
                                               cpus=cpus,
                                               memory=memory,
                                               environment_variable=environment_variable,
                                               nextflow_versions=nextflow_versions)
        r = retry_requests_post("{}/api/v2/jobs?teamId={}".format(cloudos_url,
                                                                  workspace_id),
                                data=json.dumps(params), headers=headers, verify=verify)
        if r.status_code >= 400:
            raise BadRequestException(r)
        j_id = json.loads(r.content)["jobId"]
        print('\tJob successfully launched to Lifebit Platform, please check the ' +
              f'following link: {cloudos_url}/app/advanced-analytics/analyses/{j_id}')
        return j_id

    def retrieve_cols_from_array_file(self, array_file, ds, separator, verify_ssl):
        """
        Retrieve metadata for columns from an array file stored in a directory.

        This method fetches the metadata of an array file by interacting with a directory service
        and making an API call to retrieve the file's metadata.

        Parameters
        ----------
        array_file : str
            The path to the array file whose metadata is to be retrieved.
        ds : object
            The directory service object used to list folder content.
        separator : str
            The separator used in the array file.
        verify_ssl : bool
            Whether to verify SSL certificates during the API request.

        Raises
        ------
        ValueError
            If the specified file is not found in the directory.
        BadRequestException
            If the API request to retrieve metadata fails with a status code >= 400.

        Returns
        -------
        Response
            The HTTP response object containing the metadata of the array file.
        """
        # Split the array_file path to get the directory and file name
        p = Path(array_file)
        directory = str(p.parent)
        file_name = p.name

        # fetch the content of the directory
        result = ds.list_folder_content(directory)

        # retrieve the S3 bucket name and object key for the specified file
        for file in result['files']:
            if file.get("name") == file_name:
                self.array_file_id = file.get("_id")
                s3_bucket_name = file.get("s3BucketName")
                s3_object_key = file.get("s3ObjectKey")
                s3_object_key_b64 = base64.b64encode(s3_object_key.encode()).decode()
                break
        else:
            raise ValueError(f'File "{file_name}" not found in the "{directory}" folder of the project "{self.project_name}".')

        # retrieve the metadata of the array file
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }
        url = (
            f"{self.cloudos_url}/api/v1/jobs/array-file/metadata"
            f"?separator={separator}"
            f"&s3BucketName={s3_bucket_name}"
            f"&s3ObjectKey={s3_object_key_b64}"
            f"&teamId={self.workspace_id}"
        )
        r = retry_requests_get(url, headers=headers, verify=verify_ssl)
        if r.status_code >= 400:
            raise BadRequestException(r)

        return r

    def setup_custom_script_command(self, custom_script_path, ds_custom):
        """
        Builds the command payload for a bash job that runs a File Explorer custom script.

        Parameters
        ----------
        custom_script_path : str
            File Explorer path to the custom script file (e.g. Data/scripts/run.sh).
        ds_custom : object
            An object providing access to folder content listing functionality.

        Raises
        ------
        ValueError
            If the custom script path has no folder, or the script is not found in it.

        Returns
        -------
        dict
            A dictionary containing:
                - "command": The custom script file name.
                - "customScriptFile": Details of the custom script file.
        """
        # File Explorer paths are always '/'-separated, whatever the local OS
        command_path = PurePosixPath(custom_script_path.strip('/'))
        command_dir = str(command_path.parent)
        if command_dir == '.':
            raise ValueError(f'Custom script path "{custom_script_path}" must include its folder, '
                             f'e.g. Data/{command_path.name}.')
        command_name = command_path.name
        result_script = ds_custom.list_folder_content(command_dir)
        for file in result_script.get('files', []):
            if file.get("name") == command_name:
                custom_script_item = file.get("_id")
                if not custom_script_item:
                    raise ValueError(f'Custom script "{command_name}" has no file ID.')
                break
        else:
            raise ValueError(f'Custom script "{command_name}" not found in the "{command_dir}" folder.')
        return {
            "command": f"{command_name}",
            "customScriptFile": {
                "dataItem": {
                    "kind": "File",
                    "item": f"{custom_script_item}"
                }
            }
        }

    def setup_params_array_file(self, custom_script_path, ds_custom, command, separator):
        """
        Sets up a dictionary representing command parameters, including support for custom scripts
        and array files, to be used in job execution.

        Parameters
        ----------
        custom_script_path : str
            Path to the custom script file. If None, the command is treated as text.
        ds_custom : object
            An object providing access to folder content listing functionality.
        command : str
            The command to be executed, either as text or the name of a custom script.
        separator : str
            The separator to be used for the array file.

        Returns
        -------
        dict
            A dictionary containing the command parameters, including:
                - "command": The command name or text.
                - "customScriptFile" (optional): Details of the custom script file if provided.
                - "arrayFile": Details of the array file and its separator.
        """
        if custom_script_path is not None:
            # use this in case the command is in a custom script
            cmd = self.setup_custom_script_command(custom_script_path, ds_custom)
        else:
            # use this for text commands
            cmd = {"command": command}

        # add array-file
        cmd = cmd | {
            "arrayFile": {
                "dataItem": {"kind": "File", "item": f"{self.array_file_id}"},
                "separator": f"{separator}"
            }
        }

        return cmd

    @staticmethod
    def split_array_file_params(array_parameter, workflow_type, array_file_header):
        """
        Splits and processes array parameters for a given workflow type and array file header.

        Parameters
        ----------
        array_parameter :   list
            A list of strings representing array parameters in the format "key=value".
        workflow_type : str
            The type of workflow, e.g., 'docker'.
        array_file_header : list
            A list of dictionaries representing the header of the array file.
            Each dictionary should contain "name" and "index" keys.

        Returns
        -------
        list
            A list of dictionaries, each containing processed parameter details, including:
                - prefix (str): The prefix for the parameter (e.g., "--" or "-").
                - name (str): The name of the parameter with leading dashes stripped.
                - parameterKind (str): The kind of parameter, set to "arrayFileColumn".
                - columnName (str): The name of the column derived from the parameter value.
                - columnIndex (int): The index of the column in the array file header.

        Raises
        ------
        ValueError
            If an array parameter does not contain a '=' character or is improperly formatted.
        """
        ap_params = []
        for ap in array_parameter:
            ap_split = ap.split('=')
            if len(ap_split) < 2:
                raise ValueError('Please, specify -a / --array-parameter using a single \'=\' ' +
                                'as spacer. E.g: input=value')
            ap_name = ap_split[0]
            ap_value = '='.join(ap_split[1:])
            if workflow_type == 'docker':
                ap_prefix = "--" if ap_name.startswith('--') else ("-" if ap_name.startswith('-') else '')
                ap_param = {
                    "prefix": ap_prefix,
                    "name": ap_name.lstrip('-'),
                    "parameterKind": "arrayFileColumn",
                    "columnName": ap_value,
                    "columnIndex": next((item["index"] for item in array_file_header if item["name"] == ap_value), 0)
                }
                ap_params.append(ap_param)

        return ap_params

    def docker_workflow_param_processing(self, param, project_name):
        """
        Processes a Docker workflow parameter and determines its type and associated metadata.

        Parameters
        ----------
        param : str
            The parameter string in the format '--param_name=value'.
            It can represent a file path, a glob pattern, or a simple text value.
        project_name : str
            The name of the current project to use if no specific project is extracted from the parameter.

        Returns:
            dict: A dictionary containing the processed parameter details. The structure of the dictionary depends on the type of the parameter:
            - For glob patterns:
                {
                "name": str,          # Parameter name without leading dashes.
                "prefix": str,        # Prefix ('--' or '-') based on the parameter format.
                "globPattern": str,   # The glob pattern extracted from the parameter.
                "parameterKind": str, # Always "globPattern".
                "folder": str         # Folder ID associated with the glob pattern.
            - For file paths:
                {
                "name": str,          # Parameter name without leading dashes.
                "prefix": str,        # Prefix ('--' or '-') based on the parameter format.
                "parameterKind": str, # Always "dataItem".
                "dataItem": {
                    "kind": str,      # Always "File".
                    "item": str       # File ID associated with the file path.
            - For text values:
                {
                "name": str,          # Parameter name without leading dashes.
                "prefix": str,        # Prefix ('--' or '-') based on the parameter format.
                "parameterKind": str, # Always "textValue".
                "textValue": str      # The text value extracted from the parameter.

        Notes
        -----
        - The function uses helper methods `extract_project`, `classify_pattern`, and `get_file_or_folder_id` to process the parameter.
        - If the parameter represents a file path or glob pattern, the function retrieves the corresponding file or folder ID from the cloud workspace.
        - Paths under Data/ are resolved as files even when the filename has no extension.
        - Other values without a pattern or file extension are treated as simple text values.
        """

        # split '--param_name=example_test'
        # name -> '--param_name'
        # rest -> 'example_test'
        name, rest = param.split('=', 1)

        # e.g. "/Project/Subproject/file.csv", project is "Project"
        # e.g "Data/input.csv", project is '', leaving the global project name
        # e.g "-p --test=value", project is ''
        project, file_path = extract_project(rest)
        current_project = project if project != '' else project_name

        # e.g. "/Project/Subproject/file.csv"
        command_path = Path(file_path)
        command_dir = str(command_path.parent)
        command_name = command_path.name
        _, ext = os.path.splitext(command_name)
        prefix = "--" if name.startswith('--') else ("-" if name.startswith('-') else "")
        if classify_pattern(rest) in ["regex", "glob"]:
            if not (file_path.startswith('/Data') or file_path.startswith('Data')):
                raise ValueError("The file path inside the project must start with '/Data' or 'Data'. ")

            folder = get_file_or_folder_id(self.cloudos_url, self.apikey, self.workspace_id, current_project, self.verify, command_dir, command_name, is_file=False)
            return {
                "name": f"{name.lstrip('-')}",
                "prefix": f"{prefix}",
                'globPattern': command_name,
                "parameterKind": "globPattern",
                "folder": f"{folder}"
            }
        elif ext or file_path.startswith('Data/'):
            if not (file_path.startswith('/Data') or file_path.startswith('Data')):
                raise ValueError("The file path inside the project must start with '/Data' or 'Data'. ")

            file = get_file_or_folder_id(self.cloudos_url, self.apikey, self.workspace_id, current_project, self.verify, command_dir, command_name, is_file=True)
            return {
                "name": f"{name.lstrip('-')}",
                "prefix": f"{prefix}",
                "parameterKind": "dataItem",
                "dataItem": {
                    "kind": "File",
                    "item": f"{file}"
                }
            }
        else:
            return {
                "name": f"{name.lstrip('-')}",
                "prefix": f"{prefix}",
                "parameterKind": "textValue",
                "textValue": f"{rest}"
            }

    def get_job_request_payload(self, job_id, verify=True):
        """Get the original request payload for a job.

        Parameters
        ----------
        job_id : str
            The Lifebit Platform job ID to get the payload for.
        verify : [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file.

        Returns
        -------
        dict
            The original job request payload.
        """
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }
        url = f"{self.cloudos_url}/api/v1/jobs/{job_id}/request-payload?teamId={self.workspace_id}"
        r = retry_requests_get(url, headers=headers, verify=verify)

        if r.status_code >= 400:
            raise BadRequestException(r)

        return json.loads(r.content)

    def update_parameter_value(self, parameters, param_name, new_value):
        """Update a parameter value in the parameters list.

        Parameters
        ----------
        parameters : list
            List of parameter dictionaries.
        param_name : str
            Name of the parameter to update.
        new_value : str
            New value for the parameter.

        Returns
        -------
        bool
            True if parameter was found and updated, False otherwise.
        """
        for param in parameters:
            if param.get('name') == param_name:
                # Handle different parameter kinds
                if param.get('parameterKind') == 'textValue':
                    param['textValue'] = new_value
                elif param.get('parameterKind') == 'dataItem':
                    # For data items, we need to process the value to get file/folder ID
                    # This is a simplified version - in practice you'd need more logic
                    if new_value.startswith('s3://') or new_value.startswith('az://'):
                        param['textValue'] = new_value
                        param['parameterKind'] = 'textValue'
                    else:
                        # Try to process as file/data item
                        processed_param = self.docker_workflow_param_processing(f"--{param_name}={new_value}", self.project_name)
                        param.update(processed_param)
                return True
        return False

    def get_field_from_jobs_endpoint(self, job_id, field=None, verify=True):
        """Get the resume work directory id for a job.

        Parameters
        ----------
        job_id : str
            The Lifebit Platform job ID to get the resume work directory for.
        verify : [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file.

        Returns
        -------
        str
            The resume work directory id.
        """
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }
        url = f"{self.cloudos_url}/api/v1/jobs/{job_id}?teamId={self.workspace_id}"
        r = retry_requests_get(url, headers=headers, verify=verify)
        if r.status_code >= 400:
            raise BadRequestException(r)
        if field in json.loads(r.content).keys():
            return json.loads(r.content)[field]
        else:
            raise ValueError(f"Field '{field}' not found in endpoint 'jobs'.")

    def get_source_workflow(
        self,
        job_id: str,
        verify: bool | str = True
    ) -> tuple[str | None, bool]:
        """Return a job's workflow name and whether it is a Lifebit Platform Workflow.

        Parameters:
        -----------
        job_id: string
            The Lifebit Platform job id.
        verify: boolean or string
            Whether to use SSL verification, or the path to the SSL certificate file.

        Returns:
        --------
            (workflow name, True if the workflow is a Platform Workflow (module)).
        """
        workflow = self.get_field_from_jobs_endpoint(job_id, field="workflow",
                                                     verify=verify) or {}
        return workflow.get('name'), workflow.get('group') in PLATFORM_WORKFLOW_GROUPS

    def clone_or_resume_job(self, 
                  source_job_id,
                  queue_name=None,
                  cost_limit=None,
                  master_instance=None,
                  job_name=None,
                  nextflow_version=None,
                  branch=None,
                  repository_platform='github',
                  profile=None,
                  do_not_save_logs=None,
                  use_fusion=None,
                  accelerate_saving_results=False,
                  resumable=None,
                  project_name=None,
                  parameters=None,
                  verify=True,
                  mode=None,
                  environment_variable=None):
        """Clone or resume an existing job with optional parameter overrides.

        Parameters
        ----------
        source_job_id : str
            The Lifebit Platform job ID to clone/resume from.
        queue_name : str, optional
            Name of the job queue to use.
        cost_limit : float, optional
            Job cost limit override.
        master_instance : str, optional
            Master instance type override.
        job_name : str, optional
            New job name.
        nextflow_version : str, optional
            Nextflow version override.
        branch : str, optional
            Git branch override.
        repository_platform : str, optional
            Repository platform override.
        profile : str, optional
            Nextflow profile override.
        do_not_save_logs : bool, optional
            Whether to save logs override.
        use_fusion : bool, optional
            Whether to use fusion filesystem override.
        accelerate_saving_results : bool, optional
            Whether to accelerate saving results override.
        resumable : bool, optional
            Whether to make the job resumable or not.
        project_name : str, optional
            Project name override (will look up new project ID).
        parameters : list, optional
            List of parameter overrides in format ['param1=value1', 'param2=value2'].
        verify : [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file.
        mode : str, optional
            The mode to use for the job (e.g. "clone", "resume").
        environment_variable : tuple, optional
            Nextflow runtime environment variable overrides in the form ('NXF_SYNTAX_PARSER=v2',).
            Each one replaces the variable with the same name from the original job, or is added.

        Returns
        -------
        str
            The Lifebit Platform job ID of the cloned/resumed job.
        """
        # Parse first so a malformed value fails before any API call
        environment_variable_overrides = parse_environment_variables(environment_variable)

        # Get the original job payload
        original_payload = self.get_job_request_payload(source_job_id, verify=verify)

        # Create a copy of the payload for modification
        cloned_payload = json.loads(json.dumps(original_payload))

        # remove unwanted fields
        del cloned_payload['_id']
        del cloned_payload['resourceId']


        if mode == "resume":
            try:
                cloned_payload["resumeWorkDir"] = self.get_field_from_jobs_endpoint(
                    source_job_id, field="resumeWorkDir", verify=verify
                )
            except Exception:
                raise ValueError("The job was not set as resumable when originally run")

            try:
                status = self.get_field_from_jobs_endpoint(
                    source_job_id, field="status", verify=verify
                )
            except Exception as e:
                raise ValueError(f"The job status cannot be retrieved. {e}")

            allowed_statuses = {"completed", "aborted", "failed"}
            if status not in allowed_statuses:
                raise ValueError(
                    f"Only jobs with status {', '.join(allowed_statuses)} can be resumed. "
                    f"Current job status is '{status}'"
                )

        # Override job name if provided
        if job_name:
            cloned_payload['name'] = job_name

        # Override cost limit if provided
        if cost_limit is not None:
            if 'execution' not in cloned_payload:
                cloned_payload['execution'] = {}
            cloned_payload['execution']['computeCostLimit'] = cost_limit

        # Override master instance if provided
        if master_instance:
            if 'masterInstance' not in cloned_payload:
                cloned_payload['masterInstance'] = {'requestedInstance': {}}
            cloned_payload['masterInstance']['requestedInstance']['type'] = master_instance

        # Override nextflow version if provided (only for non-docker workflows).
        # Platform Workflows keep their fixed version, as in 'job run'.
        execution_platform = cloned_payload.get('executionPlatform', 'aws')
        nextflow_versions = None
        source_workflow = None
        if nextflow_version and 'nextflowVersion' in cloned_payload:
            source_workflow = self.get_source_workflow(source_job_id, verify=verify)
            workflow_name, is_module = source_workflow
            nextflow_versions = fetch_nextflow_versions(self, workspace_id=self.workspace_id,
                                                        execution_platform=execution_platform,
                                                        verify=verify)
            cloned_payload['nextflowVersion'] = resolve_nextflow_version(
                nextflow_version=nextflow_version,
                execution_platform=execution_platform,
                is_module=is_module,
                workflow_name=workflow_name,
                nextflow_versions=nextflow_versions
            )
        elif nextflow_version and cloned_payload['executionPlatform'] == 'azure' and\
            nextflow_version not in ['22.11.1-edge', 'latest']:
            print("Azure workspace only uses Nextflow version 22.11.1-edge, option '--nextflow-version' is ignored.\n")

        # Override branch if provided
        # sometimes revision is missing from the 'request-payload' API, make sure is present
        if 'revision' not in cloned_payload or not cloned_payload.get('revision'):
            revision = self.get_field_from_jobs_endpoint(source_job_id, field="revision", verify=verify)
            cloned_payload['revision'] = revision
            # Ensure revisionType is present; if missing or empty, infer from available non-empty values
            # Note: The API should provide revisionType, but we handle missing cases
            if not cloned_payload['revision'].get('revisionType'):
                if cloned_payload['revision'].get('digest'):
                    cloned_payload['revision']['revisionType'] = 'digest'
                elif cloned_payload['revision'].get('tag'):
                    cloned_payload['revision']['revisionType'] = 'tag'
                elif cloned_payload['revision'].get('branch'):
                    cloned_payload['revision']['revisionType'] = 'branch'
                elif cloned_payload['revision'].get('commit'):
                    cloned_payload['revision']['revisionType'] = 'commit'

        if branch:
            workflow = self.get_field_from_jobs_endpoint(source_job_id, field="workflow", verify=verify)
            branches = self.get_branches(
                repository_identifier=workflow["repository"]["repositoryId"],
                owner=workflow["repository"]["owner"]["login"],
                workflow_owner_id=workflow["owner"]["id"],
                strategy=repository_platform,
                verify=verify
            )
            if branch not in [b.get('name') for b in branches.get('branches', [])]:
                raise ValueError(f"Branch '{branch}' not found in repository. Available branches: {[b.get('name') for b in branches.get('branches', [])]}")

            cloned_payload['revision']['branch'] = branch
            cloned_payload['revision']['revisionType'] = 'branch'
            # Clear other revision types when setting a branch
            cloned_payload['revision'].pop('tag', None)
            cloned_payload['revision'].pop('commit', None)

        # Override profile if provided
        if profile:
            cloned_payload['profile'] = profile

        # Override save logs if provided
        if do_not_save_logs:
            cloned_payload['saveProcessLogs'] = do_not_save_logs

        # Override use fusion if provided
        if use_fusion and cloned_payload['executionPlatform'] != 'azure':
            cloned_payload['usesFusionFileSystem'] = use_fusion
        elif use_fusion and cloned_payload['executionPlatform'] == 'azure':
            print("Azure workspace does not use fusion filesystem, option '--accelerate-file-staging' is ignored.\n")

        # Override accelerate saving results if provided
        if accelerate_saving_results:
            cloned_payload['accelerateSavingResults'] = accelerate_saving_results

        # Override resumable if provided
        if resumable and mode == "clone":
            cloned_payload['resumable'] = resumable
        elif resumable and mode == "resume":
            print("'resumable' option is only applicable when resuming a job, ignoring '--resumable' flag.\n")

        if 'command' in cloned_payload:
            cloned_payload['batch'] = {"enabled": False}
            if resumable:
                print("'resumable' option is not applicable when resuming a bash job, ignoring '--resumable' flag.\n")

        # Merge environment variable overrides into the ones of the original job, then check the
        # result against the final Nextflow version (it may have been changed with --nextflow-version)
        environment_variables = merge_environment_variables(
            cloned_payload.get('environmentVariables'), environment_variable_overrides)
        if environment_variables:
            if 'command' in cloned_payload:
                workflow_type = 'docker'
            elif 'cromwellCloudResources' in cloned_payload:
                workflow_type = 'wdl'
            else:
                workflow_type = 'nextflow'
            is_module = False
            if workflow_type == 'nextflow':
                if source_workflow is None:
                    source_workflow = self.get_source_workflow(source_job_id,
                                                               verify=verify)
                is_module = source_workflow[1]
            if (nextflow_versions is None and workflow_type == 'nextflow'
                    and not is_module):
                nextflow_versions = fetch_nextflow_versions(
                    self, workspace_id=self.workspace_id,
                    execution_platform=execution_platform, verify=verify)
            validate_environment_variables(environment_variables,
                                           cloned_payload.get('nextflowVersion'),
                                           workflow_type=workflow_type,
                                           execution_platform=execution_platform,
                                           is_module=is_module,
                                           nextflow_versions=nextflow_versions)
            cloned_payload['environmentVariables'] = environment_variables

        # Handle job queue override
        if queue_name:
            if cloned_payload['executionPlatform'] != 'azure':
                try:
                    from cloudos_cli.queue.queue import Queue
                    queue_api = Queue(self.cloudos_url, self.apikey, self.cromwell_token, self.workspace_id, verify)
                    queues = queue_api.get_job_queues()

                    queue_id = None
                    for queue in queues:
                        if queue.get("label") == queue_name or queue.get("name") == queue_name:
                            queue_id = queue.get("id") or queue.get("_id")
                            break
                    cloned_payload['batch']['jobQueue'] = queue_id
                    if not queue_id:
                        raise ValueError(f"Queue with name '{queue_name}' not found in workspace '{self.workspace_id}'")
                except Exception as e:
                    raise ValueError(f"Error filtering by queue '{queue_name}'. {str(e)}")
            else:
                print("Azure workspace does not use job queues, option '--job-queue' is ignored.\n")

        # Handle parameter overrides
        # The columnIndex is retrieved from request-payload as string, but needs to be int
        for param in cloned_payload.get('parameters', []):
            if param.get('parameterKind') == 'arrayFileColumn' and isinstance(param.get('columnIndex'), str):
                try:
                    param['columnIndex'] = int(param['columnIndex'])
                except ValueError:
                    raise ValueError(f"Invalid columnIndex value '{param['columnIndex']}' for parameter '{param.get('name')}'")
        # The textValue, as the name indicates, needs to be a string
        for param in cloned_payload.get('parameters', []):
            if param.get('parameterKind') == 'textValue':
                try:
                    param['textValue'] = str(param['textValue'])
                except ValueError:
                    raise ValueError(f"Invalid textValue value '{param['textValue']}' for parameter '{param.get('name')}'")

        if parameters:
            cloned_parameters = cloned_payload.get('parameters', [])
            for param_override in parameters:
                param_name, param_value = param_override.split('=', 1)
                param_name = param_name.lstrip('-')  # Remove leading dashes
                if not self.update_parameter_value(cloned_parameters, param_name, param_value):
                    # Parameter not found, add as new parameter
                    # Determine workflow type to set proper prefix and format
                    prefix = "--" if param_override.startswith('--') else ("-" if param_override.startswith('-') else "")
                    new_param = {
                        "prefix": prefix,
                        "name": param_name,
                        "parameterKind": "textValue",
                        "textValue": param_value
                    }
                    cloned_parameters.append(new_param)
            cloned_payload['parameters'] = cloned_parameters

        # setup project name
        if project_name:
            # get project ID
            project_id = self.get_project_id_from_name(self.workspace_id, project_name, verify=verify)
            cloned_payload['project'] = project_id

        # Send the cloned job
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }
        clean_payload = self.fix_boolean_strings(cloned_payload)

        r = retry_requests_post(f"{self.cloudos_url}/api/v2/jobs?teamId={self.workspace_id}",
                                data=json.dumps(clean_payload),
                                headers=headers,
                                verify=verify)

        if r.status_code >= 400:
            raise BadRequestException(r)

        j_id = json.loads(r.content)["jobId"]
        print(f'\tJob successfully {mode}d and launched to Lifebit Platform, please check the ' +
              f"following link: {self.cloudos_url}/app/advanced-analytics/analyses/{j_id}\n")
        return j_id

    def fix_boolean_strings(self, obj):
        """
        Recursively convert string booleans ('True', 'False') into real booleans
        inside dicts, lists, or nested structures. It excludes 'textValues' and
        'environmentVariables' as they have to remain as text even if the text is 'true'.
        """
        if isinstance(obj, dict):
            return {k: self.fix_boolean_strings(v) if k not in ('textValue', 'environmentVariables') else v
                    for k, v in obj.items()}
        elif isinstance(obj, list):
            return [self.fix_boolean_strings(v) for v in obj]
        elif isinstance(obj, str):
            if obj.lower() == "true":
                return True
            elif obj.lower() == "false":
                return False
            else:
                return obj
        else:
            return obj

    def get_job_relatedness(self, workspace_id, workdir_folder_id, limit=100, verify=True):
        """Get ALL related jobs that share the same working directory folder.

        This method retrieves all jobs sharing the same working directory folder,
        using pagination internally to fetch all results from the API.

        Parameters
        ----------
        workspace_id : str
            The Lifebit Platform workspace ID.
        workdir_folder_id : str
            The working directory folder ID to filter jobs by.
        limit : int
            Batch size for API requests (default: 100). This parameter is kept
            for backwards compatibility but fetches all jobs regardless.
        verify : [bool | str], optional
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file. Default is True.

        Returns
        -------
        dict
            A dictionary where keys are job IDs and values are dictionaries
            containing job details: status, name, user name, user surname,
            _id, createdAt, runTime, and computeCostSpent.

        Raises
        ------
        BadRequestException
            If the request fails with a status code indicating an error.
        """
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }

        # Fetch ALL related jobs using pagination
        all_jobs = []
        current_page = 1
        batch_size = limit  # API request batch size

        while True:
            params = {
                "limit": batch_size,
                "page": current_page,
                "sort": "-createdAt",
                "archived.status": "false",
                "workDirectory.folderId": workdir_folder_id,
                "teamId": workspace_id
            }

            url = f"{self.cloudos_url}/api/v2/jobs"
            response = retry_requests_get(url, params=params, headers=headers, verify=verify)

            if response.status_code >= 400:
                raise BadRequestException(response)

            content = json.loads(response.content)
            jobs = content.get("jobs", [])

            if not jobs:
                break  # No more jobs to fetch

            all_jobs.extend(jobs)

            if len(jobs) < batch_size:
                break  # Last page reached (fewer jobs than batch size)

            current_page += 1

        # Create final content with all fetched jobs
        content = {"jobs": all_jobs}

        # Process the jobs and extract the required fields
        related_jobs = {}

        for job in content.get("jobs", []):
            job_id = job.get("_id")
            if job_id:
                # Calculate runtime if both startTime and endTime exist
                run_time = None
                start_time = job.get("startTime")
                end_time = job.get("endTime")
                if start_time and end_time:
                    try:
                        start_dt = datetime.fromisoformat(start_time.replace('Z', '+00:00'))
                        end_dt = datetime.fromisoformat(end_time.replace('Z', '+00:00'))
                        run_time = (end_dt - start_dt).total_seconds()
                    except (ValueError, AttributeError):
                        run_time = None

                # Extract user information
                user_info = job.get("user", {})

                related_jobs[job_id] = {
                    "_id": job_id,
                    "status": job.get("status"),
                    "name": job.get("name"),
                    "user_name": user_info.get("name"),
                    "user_surname": user_info.get("surname"),
                    "createdAt": job.get("createdAt"),
                    "runTime": run_time,
                    "computeCostSpent": job.get("computeCostSpent")
                }

        return related_jobs

    def get_parent_job(self, workspace_id, folder_id, verify=True):
        """Get the parent job of a given folder.

        Parameters
        ----------
        workspace_id : str
            The Lifebit Platform workspace ID.
        folder_id : str
            The ID of the folder whose parent job is to be retrieved.
        verify : [bool | str], optional
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file. Default is True.

        Returns
        -------
        dict
            A dictionary containing details of the parent job.

        Raises
        ------
        BadRequestException
            If the request fails with a status code indicating an error.
        """
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }

        params = {
            "id": folder_id,
            "status": "ready",
            "teamId": workspace_id
        }

        url = f"{self.cloudos_url}/api/v1/folders/"
        response = retry_requests_get(url, params=params, headers=headers, verify=verify)

        if response.status_code >= 400:
            raise BadRequestException(response)

        content = json.loads(response.content)

        # The API returns a list of folders; we need to extract the parent job ID from the first item (if present)
        if isinstance(content, list) and content:
            parent_job_id = content[0].get("parent", {}).get("id")
        else:
            parent_job_id = None

        if not parent_job_id:
            return None
        else:
            return parent_job_id

    def delete_job_results(self, job_id, mode, verify=True):
        """Delete job results folder.

        Parameters
        ----------
        job_id : str
            The Lifebit Platform job ID whose results folder is to be deleted.
        mode : str
            The mode to use for deletion (e.g., "analysisResults" or "workDirectory").
        verify : [bool|string]
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file. Default is True.

        Returns
        -------
        dict
            A dictionary containing the deletion response from the API.

        Raises
        ------
        BadRequestException
            If the request fails with a status code indicating an error.
        ValueError
            If the folder ID is invalid or the folder does not exist.
        """
        if mode not in ["analysisResults", "workDirectory"]:
            raise ValueError(f"Invalid mode '{mode}'. Supported modes are 'analysisResults' and 'workDirectory'.")

        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }
        url = f"{self.cloudos_url}/api/v1/jobs/{job_id}/data?properties[]={mode}&teamId={self.workspace_id}"
        response = retry_requests_delete(url, headers=headers, verify=verify)

        # Handle specific status codes according to API specification
        if response.status_code == 204:
            # NoContent - successful deletion
            return {"message": "Results deleted successfully", "status": "deleted"}
        elif response.status_code == 400:
            raise ValueError(f"Operation not permitted. Your workspace does not have the option to delete {'results' if mode == 'analysisResults' else 'intermediate'} folders enabled. Please consult with the organisation owner to enable this feature.")
        elif response.status_code == 401:
            raise ValueError("Unauthorized. Invalid or missing API key.")
        elif response.status_code == 403:
            raise ValueError("Forbidden. You don't have permission to delete this folder.")
        elif response.status_code == 404:
            if response.content:
                try:
                    error_message = json.loads(response.content).get('message', f"Job with ID '{job_id}' not found or data does not exist.")
                except (json.JSONDecodeError, KeyError):
                    error_message = f"Job with ID '{job_id}' not found or data does not exist."
            else:
                error_message = f"Job with ID '{job_id}' not found or data does not exist."
            raise ValueError(error_message)
        elif response.status_code == 409:
            raise ValueError("Conflict. The folder cannot be deleted due to a conflict (e.g., folder is not empty or has dependencies).")
        elif response.status_code == 500:
            raise ValueError("Internal server error. The server encountered an error while processing the deletion request.")
        elif response.status_code >= 400:
            raise BadRequestException(response)

        # For any other successful response, parse content if available
        if response.content:
            return json.loads(response.content)
        return {"message": f"'{mode}' deleted successfully"}

    def get_branches(self, repository_identifier, owner, workflow_owner_id,
                     strategy='github', branch_name='', page=1, limit=100, verify=True):
        """Get branches from a GitHub repository with pagination support.

        Parameters
        ----------
        repository_identifier : str
            The GitHub repository identifier (repository ID).
        owner : str
            The owner of the repository (e.g., 'lifebit-ai').
        workflow_owner_id : str
            The workflow owner ID in Lifebit Platform.
        strategy : str, optional
            The repository strategy/platform (default is 'github').
        branch_name : str, optional
            Filter branches by name. Default is '' (empty string to get all branches).
        page : int, optional
            Page number for pagination. Default is 1.
        limit : int, optional
            Number of results per page. Default is 100.
        verify : [bool|string], optional
            Whether to use SSL verification or not. Alternatively, if
            a string is passed, it will be interpreted as the path to
            the SSL certificate file. Default is True.

        Returns
        -------
        dict
            A dictionary containing all branches information from the API.
            Structure: {"branches": [...], "total": <total_count>}

        Raises
        ------
        BadRequestException
            If the request fails with a status code indicating an error.
        """
        headers = {
            "Content-type": "application/json",
            "apikey": self.apikey
        }

        all_branches = []
        current_page = 1
        total = None

        while True:
            params = {
                "repositoryIdentifier": repository_identifier,
                "owner": owner,
                "workflowOwnerId": workflow_owner_id,
                "branchName": branch_name,
                "page": current_page,
                "limit": limit,
                "teamId": self.workspace_id
            }

            url = f"{self.cloudos_url}/api/v1/git/{strategy}/getBranches"
            response = retry_requests_get(url, params=params, headers=headers, verify=verify)

            if response.status_code >= 400:
                raise BadRequestException(response)

            content = json.loads(response.content)
            branches = content.get("branches", [])

            if total is None:
                total = content.get("total")

            if not branches:
                break  # No more branches to fetch

            all_branches.extend(branches)

            # Check if we've fetched all branches (only if total is provided)
            if total is not None and len(all_branches) >= total:
                break

            current_page += 1

        return {"branches": all_branches, "total": total or len(all_branches)}


def fetch_job_page(cl, workspace_id, page_num, page_size, last_n_jobs, archived, verify_ssl,
                   filter_status, filter_job_name, filter_project, filter_workflow,
                   filter_job_id, filter_only_mine, filter_owner, filter_queue, last):
    """Helper function to fetch a specific page of jobs.
    Parameters
    ----------
    cl : Cloudos
        Lifebit Platform API client instance
    workspace_id : str
        The Lifebit Platform workspace ID
    page_num : int
        Page number to fetch (1-indexed)
    page_size : int
        Number of jobs per page
    last_n_jobs : int or None
        Last N jobs parameter (should be None for pagination mode)
    archived : bool
        Whether to include archived jobs
    verify_ssl : bool or str
        SSL verification setting
    filter_status : str or None
        Status filter
    filter_job_name : str or None
        Job name filter
    filter_project : str or None
        Project filter
    filter_workflow : str or None
        Workflow filter
    filter_job_id : str or None
        Job ID filter
    filter_only_mine : bool
        Filter for user's own jobs
    filter_owner : str or None
        Owner filter
    filter_queue : str or None
        Queue filter
    last : bool
        Use latest workflow for duplicates
    Returns
    -------
    dict
        Dictionary with 'jobs' list and 'pagination_metadata' dict
    """
    result = cl.get_job_list(
        workspace_id,
        last_n_jobs=last_n_jobs,
        page=page_num,
        page_size=page_size,
        archived=archived,
        verify=verify_ssl,
        filter_status=filter_status,
        filter_job_name=filter_job_name,
        filter_project=filter_project,
        filter_workflow=filter_workflow,
        filter_job_id=filter_job_id,
        filter_only_mine=filter_only_mine,
        filter_owner=filter_owner,
        filter_queue=filter_queue,
        last=last
    )
    return result


def create_api_pagination_callback(cl, workspace_id, page_size, archived, verify_ssl,
                                    filter_status, filter_job_name, filter_project, filter_workflow,
                                    filter_job_id, filter_only_mine, filter_owner, filter_queue, last):
    """Create a pagination callback that fetches pages from the API.
    
    Parameters
    ----------
    cl : Cloudos
        Lifebit Platform API client instance
    workspace_id : str
        The Lifebit Platform workspace ID
    page_size : int
        Number of jobs per page
    archived : bool
        Whether to include archived jobs
    verify_ssl : bool or str
        SSL verification setting
    filter_status : str or None
        Status filter
    filter_job_name : str or None
        Job name filter
    filter_project : str or None
        Project filter
    filter_workflow : str or None
        Workflow filter
    filter_job_id : str or None
        Job ID filter
    filter_only_mine : bool
        Filter for user's own jobs
    filter_owner : str or None
        Owner filter
    filter_queue : str or None
        Queue filter
    last : bool
        Use latest workflow for duplicates
        
    Returns
    -------
    callable
        Callback function that takes page_num and returns job page data
    """
    def api_fetch_callback(page_num):
        return fetch_job_page(
            cl, workspace_id, page_num, page_size, None, archived, verify_ssl,
            filter_status, filter_job_name, filter_project, filter_workflow,
            filter_job_id, filter_only_mine, filter_owner, filter_queue, last
        )
    return api_fetch_callback


def create_client_pagination_callback(all_jobs, page_size):
    """Create a pagination callback that paginates already-fetched jobs client-side.
    
    Used when jobs have been pre-filtered client-side (e.g., by queue) and we
    want to paginate through the cached results.
    
    Parameters
    ----------
    all_jobs : list
        List of all jobs to paginate through
    page_size : int
        Number of jobs per page
        
    Returns
    -------
    callable
        Callback function that takes page_num and returns job page data
    """
    def client_fetch_callback(page_num):
        """Paginate client-side filtered results"""
        start_idx = (page_num - 1) * page_size
        end_idx = start_idx + page_size
        page_jobs = all_jobs[start_idx:end_idx]
        
        # Return with updated pagination metadata
        return {
            'jobs': page_jobs,
            'pagination_metadata': {
                'Pagination-Count': len(all_jobs),
                'Pagination-Page': page_num,
                'Pagination-Limit': page_size,
                '_client_filtered': True
            }
        }
    return client_fetch_callback


