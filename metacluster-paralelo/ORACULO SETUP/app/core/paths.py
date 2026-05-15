# -*- coding: utf-8 -*-
"""
Gerenciamento centralizado de caminhos do MetaCluster.

Todas as referências a arquivos e diretórios devem passar por esta classe.
Isso facilita:
- Mudança de estrutura de pastas
- Testes com diretórios temporários
- Configuração de caminhos alternativos
"""

from pathlib import Path
from typing import Optional
import os


class Paths:
    """
    Gerenciador centralizado de caminhos da aplicação.

    Uso:
        paths = Paths()  # usa diretório do app
        paths = Paths('/custom/path')  # usa diretório customizado

        paths.config / 'settings.json'  # data/config/settings.json
        paths.logs / 'app.log'          # data/logs/app.log
    """

    def __init__(self, base_dir: Optional[str] = None):
        """
        Inicializa o gerenciador de caminhos.

        Args:
            base_dir: Diretório base da aplicação. Se None, usa o diretório
                     onde o arquivo paths.py está localizado (subindo 2 níveis).
        """
        if base_dir:
            self._base = Path(base_dir)
        else:
            # Sobe de app/core/ para a raiz do ORACULO SETUP
            self._base = Path(__file__).parent.parent.parent

        # Garante que os diretórios de dados existem
        self._ensure_data_dirs()

    def _ensure_data_dirs(self) -> None:
        """Cria os diretórios de dados se não existirem."""
        for subdir in ['config', 'logs', 'cache', 'history', 'backups', 'exports']:
            (self.data / subdir).mkdir(parents=True, exist_ok=True)

    # =========================================================================
    # Diretórios principais
    # =========================================================================

    @property
    def base(self) -> Path:
        """Diretório raiz da aplicação (ORACULO SETUP)."""
        return self._base

    @property
    def app(self) -> Path:
        """Diretório do pacote app/."""
        return self._base / 'app'

    @property
    def data(self) -> Path:
        """Diretório de dados data/."""
        return self._base / 'data'

    # =========================================================================
    # Subdiretórios de dados
    # =========================================================================

    @property
    def config(self) -> Path:
        """Diretório de configurações (settings.json, strategies.json)."""
        return self.data / 'config'

    @property
    def logs(self) -> Path:
        """Diretório de logs (app.log, orders.log)."""
        return self.data / 'logs'

    @property
    def cache(self) -> Path:
        """Diretório de cache (ticks, clusters temporários)."""
        return self.data / 'cache'

    @property
    def history(self) -> Path:
        """Diretório de histórico (trades, entry_log)."""
        return self.data / 'history'

    @property
    def backups(self) -> Path:
        """Diretório de backups."""
        return self.data / 'backups'

    @property
    def exports(self) -> Path:
        """Diretório de exportações."""
        return self.data / 'exports'

    # =========================================================================
    # Arquivos específicos
    # =========================================================================

    @property
    def visual_settings(self) -> Path:
        """Arquivo de configurações visuais."""
        return self.config / 'visual_settings.json'

    @property
    def strategies(self) -> Path:
        """Arquivo de estratégias."""
        return self.config / 'strategies.json'

    @property
    def entry_log(self) -> Path:
        """Log de entradas (ordens)."""
        return self.history / 'entry_log.jsonl'

    @property
    def app_log(self) -> Path:
        """Log principal da aplicação."""
        return self.logs / 'app.log'

    @property
    def version_file(self) -> Path:
        """Arquivo de versão."""
        return self._base / 'VERSION.txt'

    # =========================================================================
    # Arquivos legados (para migração gradual)
    # =========================================================================

    @property
    def legacy_visual_settings(self) -> Path:
        """Arquivo visual_settings.json na raiz (legado)."""
        return self._base / 'visual_settings.json'

    @property
    def legacy_strategies(self) -> Path:
        """Arquivo strategies.json na raiz (legado)."""
        return self._base / 'strategies.json'

    @property
    def legacy_entry_log(self) -> Path:
        """Arquivo entry_log.jsonl na raiz (legado)."""
        return self._base / 'entry_log.jsonl'

    # =========================================================================
    # Métodos utilitários
    # =========================================================================

    def get_backup_path(self, filename: str, timestamp: Optional[str] = None) -> Path:
        """
        Gera caminho para arquivo de backup.

        Args:
            filename: Nome do arquivo original
            timestamp: Sufixo de timestamp (opcional)

        Returns:
            Path para o arquivo de backup
        """
        if timestamp:
            stem = Path(filename).stem
            suffix = Path(filename).suffix
            return self.backups / f"{stem}_{timestamp}{suffix}"
        return self.backups / filename

    def get_cache_path(self, key: str, suffix: str = '.cache') -> Path:
        """
        Gera caminho para arquivo de cache.

        Args:
            key: Chave identificadora do cache
            suffix: Extensão do arquivo

        Returns:
            Path para o arquivo de cache
        """
        # Sanitiza a chave para nome de arquivo válido
        safe_key = "".join(c if c.isalnum() or c in '-_' else '_' for c in key)
        return self.cache / f"{safe_key}{suffix}"

    def migrate_legacy_files(self) -> dict:
        """
        Migra arquivos da estrutura antiga para a nova.

        Returns:
            Dict com status da migração {'arquivo': 'status'}
        """
        import shutil
        from datetime import datetime

        migrations = {}

        # Lista de arquivos para migrar: (legado, novo)
        files_to_migrate = [
            (self.legacy_visual_settings, self.visual_settings),
            (self.legacy_strategies, self.strategies),
            (self.legacy_entry_log, self.entry_log),
        ]

        for legacy, new in files_to_migrate:
            name = legacy.name
            if legacy.exists():
                if new.exists():
                    # Ambos existem - backup do legado
                    ts = datetime.now().strftime('%Y%m%d_%H%M%S')
                    backup = self.get_backup_path(name, ts)
                    shutil.copy2(legacy, backup)
                    migrations[name] = f'backed_up_to_{backup.name}'
                else:
                    # Só legado existe - copia para novo
                    shutil.copy2(legacy, new)
                    migrations[name] = 'migrated'
            else:
                if new.exists():
                    migrations[name] = 'already_in_new_location'
                else:
                    migrations[name] = 'not_found'

        return migrations

    def __repr__(self) -> str:
        return f"Paths(base='{self._base}')"


# Instância global para uso conveniente
_default_paths: Optional[Paths] = None


def get_paths(base_dir: Optional[str] = None) -> Paths:
    """
    Obtém instância do gerenciador de caminhos.

    Uso singleton para a instância padrão, mas permite criar
    instâncias customizadas para testes.

    Args:
        base_dir: Se fornecido, cria nova instância com este diretório.
                 Se None, retorna a instância singleton padrão.

    Returns:
        Instância de Paths
    """
    global _default_paths

    if base_dir:
        return Paths(base_dir)

    if _default_paths is None:
        _default_paths = Paths()

    return _default_paths
