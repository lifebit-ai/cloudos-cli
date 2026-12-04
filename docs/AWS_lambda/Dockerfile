# Use AWS Lambda Python base image
FROM public.ecr.aws/lambda/python:3.10@sha256:a186376a7ce688779aa3c0e3b086ed78cec42b5eeb21754d8de65fd315a69e24

# Install system dependencies
RUN yum update -y && \
    yum install -y gcc python3-devel git openblas-devel lapack-devel && \
    yum clean all && \
    rm -rf /var/cache/yum

# Set working directory
WORKDIR ${LAMBDA_TASK_ROOT}

# Clone the specific branch of cloudos-cli
RUN git clone https://github.com/lifebit-ai/cloudos-cli.git cloudos-cli && \
    cd cloudos-cli

# Install dependencies
RUN pip install --no-cache-dir \
    numpy==1.21.6 \
    urllib3==1.26.15 \
    ./cloudos-cli

# Copy data
COPY lambda_function.py ${LAMBDA_TASK_ROOT}/lambda_function.py

# Set the CMD to your lambda handler
CMD [ "lambda_function.lambda_handler" ]
