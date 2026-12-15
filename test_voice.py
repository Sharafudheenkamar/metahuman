import subprocess

text = "Hello! Welcome to your interview. Can you introduce yourself?"

subprocess.run(
    [
        "python", "-m", "piper",
        "--model", "voices/en_US-ryan-medium.onnx",
        "--output_file", "test.wav"
    ],
    input=text,
    text=True,
    check=True
)

print("Audio generated successfully!")
