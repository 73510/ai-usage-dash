"""Resolve npm CLI wrappers before launching a console-free Windows child."""
import os
from pathlib import Path
import shutil


def cli_command(command: list[str]) -> list[str]:
    if os.name != 'nt' or Path(command[0]).suffix.lower() not in ('.cmd', '.bat'):
        return command
    wrapper = Path(command[0])
    packages = {'claude': ('@anthropic-ai/claude-code', 'cli.js'),
                'codex': ('@openai/codex', 'bin/codex.js')}
    package = packages.get(wrapper.stem.lower())
    if package:
        base = wrapper.parent / 'node_modules' / package[0]
        native = base / 'bin' / (wrapper.stem.lower() + '.exe')
        if native.is_file():
            return [str(native), *command[1:]]
        script = base / package[1]
        node = shutil.which('node')
        if script.is_file() and node:
            return [node, str(script), *command[1:]]
    raise ValueError(f'{wrapper.stem} 실행 파일을 찾지 못했습니다. CLI를 다시 설치하세요.')
