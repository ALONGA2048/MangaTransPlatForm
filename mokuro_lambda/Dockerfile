FROM public.ecr.aws/lambda/python:3.12

ENV PYTHONDONTWRITEBYTECODE=1 \
    XDG_CACHE_HOME=/opt/mokuro/cache \
    HF_HOME=/tmp/mokuro-hf \
    HF_HUB_DISABLE_TELEMETRY=1 \
    OMP_NUM_THREADS=2 \
    MKL_NUM_THREADS=2

RUN dnf install -y mesa-libGL libgomp glib2 && dnf clean all
COPY requirements.txt /tmp/mokuro-requirements.txt
RUN pip install --no-cache-dir --index-url https://download.pytorch.org/whl/cpu torch==2.7.1 torchvision==0.22.1 \
    && pip install --no-cache-dir -r /tmp/mokuro-requirements.txt

RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('kha-white/manga-ocr-base', revision='aa6573bd10b0d446cbf622e29c3e084914df9741', local_dir='/opt/mokuro/model', allow_patterns=['*.json', 'vocab.txt', 'pytorch_model.bin']); from mokuro.cache import cache; assert cache.comic_text_detector.stat().st_size > 1000000"
RUN echo '1f90fa60aeeb1eb82e2ac1167a66bf139a8a61b8780acd351ead55268540cccb  /opt/mokuro/cache/manga-ocr/comictextdetector.pt' | sha256sum -c -
ENV HF_HUB_OFFLINE=1 \
    TRANSFORMERS_OFFLINE=1

RUN chmod -R a+rX /opt/mokuro
COPY worker.py ${LAMBDA_TASK_ROOT}/worker.py
CMD ["worker.handler"]
