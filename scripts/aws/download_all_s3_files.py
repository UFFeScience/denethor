"""Download every object under a prefix of an S3 bucket to a local folder.

Usage: python scripts/aws/download_all_s3_files.py <bucket> <prefix> <destination folder>
"""
import argparse
import os

import boto3


def download_files_from_path(bucket_name, bucket_path, destination_folder):
    # Cria um cliente S3
    s3 = boto3.client('s3')

    # Lista os objetos no bucket com o prefixo especificado
    response = s3.list_objects_v2(Bucket=bucket_name, Prefix=bucket_path)

    # Verifica se há arquivos no caminho especificado
    if 'Contents' not in response:
        print(f"O caminho '{bucket_path}' no bucket '{bucket_name}' está vazio ou não existe.")
        return

    # Baixa cada arquivo
    for obj in response['Contents']:
        file_name = obj['Key']
        # Remove o prefixo do caminho para salvar localmente
        relative_path = os.path.relpath(file_name, bucket_path)
        destination_path = os.path.join(destination_folder, relative_path)

        # Cria diretórios, se necessário
        os.makedirs(os.path.dirname(destination_path), exist_ok=True)

        print(f"Baixando {file_name} para {destination_path}...")
        s3.download_file(bucket_name, file_name, destination_path)

    print("Download concluído.")


def main(argv=None):
    parser = argparse.ArgumentParser(description="Download every object under a prefix of an S3 bucket.")
    parser.add_argument("bucket", help="name of the S3 bucket")
    parser.add_argument("prefix", help="key prefix of the objects to download (e.g. tree)")
    parser.add_argument("destination", help="local folder that receives the objects (e.g. resources/data/tree_files)")
    args = parser.parse_args(argv)
    download_files_from_path(args.bucket, args.prefix, args.destination)


if __name__ == "__main__":
    main()
