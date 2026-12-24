import subprocess

video_entrada = "video1.mp4"
video_saida = "video1_cortado.mp4"

inicio = "00:16:00"
fim = "01:16:47"

comando = [
    "ffmpeg",
    "-ss",
    inicio,  # Antes do -i para busca instantânea
    "-to",
    fim,
    "-i",
    video_entrada,
    "-c",
    "copy",
    video_saida,
]

subprocess.run(comando, check=True)