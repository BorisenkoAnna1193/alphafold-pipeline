import time

import boto3
from rate_limiter import RateLimiter


def ensure_bucket(s3, bucket):  # создаем бакет, если его нет
    try:
        s3.head_bucket(Bucket=bucket)
        print(f"Bucket '{bucket}' already exists.")
    except Exception:
        print(f"Bucket '{bucket}' does not exist. Creating it...")
        s3.create_bucket(Bucket=bucket)
        print(f"Bucket '{bucket}' created successfully.")


# Шаг 2. Загрузить ОДИН файл


# s3.upload_file(локальный_путь, бакет, ключ).
# Ключ — это «путь» внутри бакета,
# например alphafold/P04637/metadata.json.
# Проверь в консоли, что файл появился.
def load_file_to_bronze(s3, local_path, bucket, key):
    try:
        s3.upload_file(local_path, bucket, key)
        print(f"File '{local_path}' uploaded to bucket '{bucket}' with key '{key}'.")
    except Exception as e:
        print(f"Failed to upload file '{local_path}' to bucket '{bucket}': {e}")


# def test_minio_connection():
# Create a MinIO client
minio_client = boto3.client(
    "s3",
    endpoint_url="http://localhost:9000",
    aws_access_key_id="admin",
    aws_secret_access_key="topsecret123",
)

# List buckets to test the connection
# resp = minio_client.list_buckets()
# print("подключилась, бакетов:", len(resp["Buckets"]))
# for b in resp["Buckets"]:
#     print(b["Name"])
# ensure_bucket(minio_client, "mini-o-data")
# print("Второй запуск теста подключения к MinIO")
# ensure_bucket(minio_client, "mini-o-data")  # Проверка существования бакета

# minio_client.put_object(Bucket="mini-o-data", Key="test.txt", Body=b"Hello, MinIO!")
# load_file_to_bronze(minio_client, "downloads/Q9UG01_pae.png", "mini-o-data", "downloads/Q9UG01_pae")

limiter = RateLimiter(min_interval=0.5)  # 2 запроса в секунду
start = time.monotonic()
for _ in range(5):
    limiter.wait_for_slot()
print(round(time.monotonic() - start, 1))
