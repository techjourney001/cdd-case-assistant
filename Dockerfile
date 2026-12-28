FROM python:3.11-slim
WORKDIR /app
RUN useradd --create-home analyst && mkdir local && chown analyst local
COPY pyproject.toml ./
COPY src src
RUN pip install --no-cache-dir -e .
ENV EMBEDDING_DIR=/opt/embedding
RUN python -m case_assistant.embedding
COPY . .
USER analyst
EXPOSE 8501
HEALTHCHECK --interval=10s --timeout=5s --start-period=20s CMD python -c "import urllib.request as u; u.urlopen('http://localhost:8501/_stcore/health')"
CMD ["streamlit", "run", "streamlit_app.py", "--server.address=0.0.0.0", "--server.headless=true"]
