FROM python:3.12-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
ENV MPLBACKEND=Agg
# default: run the self-tests. See README for generating drawings and testing a model.
CMD ["python", "src/app.py", "--selftest"]
