import os
from pathlib import Path
from typing import Union
from config.settings import SOURCE_VIDEOS_DIR

class SourceDirectoryProtectionError(PermissionError):
    """Raised when an operation attempts to write, delete, move, or overwrite inside protected source directories."""
    pass

def _normalize_path(path: Union[str, Path]) -> Path:
    return Path(path).resolve()

def is_protected_source_path(path: Union[str, Path]) -> bool:
    """
    Checks if a given path is located inside or is the protected SOURCE_VIDEOS_DIR.
    Performs case-insensitive check on Windows.
    """
    target = _normalize_path(path)
    source_dir = _normalize_path(SOURCE_VIDEOS_DIR)

    # Convert to lowercase strings for case-insensitive Windows comparison
    target_str = str(target).lower().replace("/", "\\")
    source_str = str(source_dir).lower().replace("/", "\\")

    if target_str == source_str:
        return True

    # Check if target starts with source_dir + backslash
    if not source_str.endswith("\\"):
        source_str += "\\"

    return target_str.startswith(source_str)

def assert_safe_write_path(path: Union[str, Path], operation: str = "escrita") -> Path:
    """
    Validates that a path is NOT located within the protected source directory.
    Raises SourceDirectoryProtectionError if violated.
    """
    target = _normalize_path(path)
    if is_protected_source_path(target):
        err_msg = (
            f"[SEGURANÇA BLOQUEADA] Tentativa de {operation} na pasta protegida de brutos: '{target}'. "
            f"A pasta '{SOURCE_VIDEOS_DIR}' é estritamente READ-ONLY (apenas LISTAR, LER e COPIAR são permitidos)."
        )
        raise SourceDirectoryProtectionError(err_msg)
    return target

def assert_safe_ffmpeg_output(input_path: Union[str, Path], output_path: Union[str, Path]) -> Path:
    """
    Guarantees that FFmpeg output is never identical to input and never targets the source directory.
    """
    in_norm = _normalize_path(input_path)
    out_norm = _normalize_path(output_path)

    if in_norm == out_norm:
        raise ValueError(
            f"[SEGURANÇA BLOQUEADA] O arquivo de saída do FFmpeg não pode ser idêntico ao de entrada: '{out_norm}'"
        )

    return assert_safe_write_path(out_norm, "saída do FFmpeg")

def safe_open(path: Union[str, Path], mode: str = "r", *args, **kwargs):
    """
    Safely opens a file, guaranteeing that protected source directories
    cannot be opened in any writing, appending, creating, or modifying modes.
    """
    write_modes = {"w", "a", "x", "+"}
    if any(char in mode for char in write_modes):
        assert_safe_write_path(path, f"abertura em modo de escrita ('{mode}')")
    return open(path, mode, *args, **kwargs)

def safe_delete(path: Union[str, Path]) -> None:
    """Safely deletes a file, asserting that it is NOT inside protected source directories."""
    target = assert_safe_write_path(path, "exclusão")
    Path(target).unlink()

def safe_rename(src: Union[str, Path], dst: Union[str, Path]) -> None:
    """Safely renames a file, asserting that neither source nor destination is inside protected source directories."""
    s = assert_safe_write_path(src, "renomeação (origem)")
    d = assert_safe_write_path(dst, "renomeação (destino)")
    Path(s).rename(d)

def safe_move(src: Union[str, Path], dst: Union[str, Path]) -> None:
    """Safely moves a file, asserting that neither source nor destination is inside protected source directories."""
    import shutil
    s = assert_safe_write_path(src, "movimentação (origem)")
    d = assert_safe_write_path(dst, "movimentação (destino)")
    shutil.move(s, d)

