"""
Servidor local de desenvolvimento para o modulo ESTUDO NA PRATICA.

Uso:
    python server.py              # porta 8080
    python server.py 9000         # porta custom

Serve:
    /              -> public/index.html (menu de aulas)
    /aula.html     -> visualizador
    /data/*.json   -> aulas pre-computadas
    /public/*      -> estaticos (css, js, assets)

Depois de testado, hospedar em qualquer static host (GitHub Pages,
Netlify, Vercel, ou subpasta do site PHP). Nenhuma logica roda aqui
alem de servir arquivos estaticos.
"""
import http.server
import os
import socketserver
import sys


ROOT = os.path.dirname(os.path.abspath(__file__))


class Handler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=ROOT, **kwargs)

    def translate_path(self, path):
        clean = path.split('?', 1)[0].split('#', 1)[0]
        if clean == '/' or clean == '':
            return os.path.join(ROOT, 'public', 'index.html')
        if clean.startswith('/aula') and clean.endswith('.html'):
            return os.path.join(ROOT, 'public', clean.lstrip('/'))
        if (clean.startswith('/css/') or clean.startswith('/js/')
                or clean.startswith('/assets/')):
            return os.path.join(ROOT, 'public', clean.lstrip('/'))
        return super().translate_path(path)

    def end_headers(self):
        self.send_header('Cache-Control', 'no-store')
        super().end_headers()

    def log_message(self, fmt, *args):
        sys.stdout.write(f"[{self.log_date_time_string()}] {fmt % args}\n")


def main():
    port = 8080
    if len(sys.argv) > 1:
        try:
            port = int(sys.argv[1])
        except ValueError:
            print(f"porta invalida: {sys.argv[1]}")
            sys.exit(1)

    with socketserver.TCPServer(('127.0.0.1', port), Handler) as httpd:
        print(f"ESTUDO NA PRATICA rodando em http://127.0.0.1:{port}/")
        print("Ctrl+C para parar.")
        try:
            httpd.serve_forever()
        except KeyboardInterrupt:
            print("\nParando.")


if __name__ == '__main__':
    main()
