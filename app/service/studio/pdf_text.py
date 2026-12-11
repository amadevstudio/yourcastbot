"""The text of a PDF, read in a process of its own: stdin the file, stdout JSON {title, text, pages}.

A PDF is user data and pypdf's parser can be made to loop or eat memory (a crafted file, a "PDF
bomb"); source.pdf_text runs this script with a wall-clock timeout, and it limits its own memory and
CPU (the arguments) before pypdf is imported, so
the worst a file does is fail itself. Only pypdf is imported here.
Lock: python app/service/studio/test_source.py
"""
import json
import sys

MAX_PAGES = 300


def read(data, max_chars):
    import io
    from pypdf import PdfReader
    reader = PdfReader(io.BytesIO(data))
    if reader.is_encrypted and not reader.decrypt(''):
        return {'error': 'encrypted'}
    title = ''
    try:
        title = str((reader.metadata or {}).get('/Title') or '').strip()
    except Exception:
        title = ''
    parts, size = [], 0
    for number, page in enumerate(reader.pages):
        if number >= MAX_PAGES or size > max_chars:
            break
        try:
            text = page.extract_text() or ''
        except Exception:
            continue
        parts.append(text)
        size += len(text)
    return {'title': title[:300], 'text': '\n\n'.join(parts), 'pages': len(reader.pages)}


def limit(memory_bytes, cpu_seconds):
    import os
    import resource
    os.nice(10)  # one CPU on the server: the bot's own work goes first
    resource.setrlimit(resource.RLIMIT_AS, (memory_bytes, memory_bytes))
    resource.setrlimit(resource.RLIMIT_CPU, (cpu_seconds, cpu_seconds))


def main():
    max_chars = int(sys.argv[1]) if len(sys.argv) > 1 else 200000
    if len(sys.argv) > 3:
        limit(int(sys.argv[2]), int(sys.argv[3]))
    try:
        result = read(sys.stdin.buffer.read(), max_chars)
    except Exception as e:  # a broken file: said, never a traceback with its content
        result = {'error': type(e).__name__}
    sys.stdout.write(json.dumps(result))


if __name__ == '__main__':
    main()
