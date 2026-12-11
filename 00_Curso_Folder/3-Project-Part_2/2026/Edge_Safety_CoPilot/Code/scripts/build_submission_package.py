"""Empacotador e validador da entrega final (grupo_guilherme_edge_safety_copilot_part2.zip)."""

import argparse
import shutil
import zipfile
from pathlib import Path
from typing import List


EXCLUDED_NAMES = {
    ".git",
    ".venv",
    "venv",
    "env",
    "__pycache__",
    ".pytest_cache",
    "dist",
    "Report",
    "Video",
}


def copy_clean_code(src_root: Path, code_dst: Path) -> None:
    """Copia o codigo fonte e documentacao tecnica sem caches, venvs ou zips."""
    if code_dst.exists():
        shutil.rmtree(code_dst)

    def _ignore(directory: str, names: List[str]) -> List[str]:
        ignored: List[str] = []
        rel_dir = Path(directory).relative_to(src_root)
        for name in names:
            if rel_dir == Path(".") and name in EXCLUDED_NAMES:
                ignored.append(name)
            elif name in {"__pycache__", ".pytest_cache", ".DS_Store", "Thumbs.db"}:
                ignored.append(name)
            elif name.endswith((".pyc", ".pyo", ".zip", ".log")):
                ignored.append(name)
        return ignored

    shutil.copytree(src_root, code_dst, ignore=_ignore)


def build_package(repo_root: Path, team_id: str, project_slug: str, sem_video: bool = False) -> Path:
    team_folder_prefix = team_id.lower().replace(" ", "_")
    pkg_name = f"{team_folder_prefix}_{project_slug}_part2"
    dist_dir = repo_root / "dist"
    staging_dir = dist_dir / (pkg_name + ("_sem_video" if sem_video else ""))
    if staging_dir.exists():
        shutil.rmtree(staging_dir)

    report_dir = staging_dir / "Report"
    code_dir = staging_dir / "Code"
    video_dir = staging_dir / "Video"
    report_dir.mkdir(parents=True, exist_ok=True)
    video_dir.mkdir(parents=True, exist_ok=True)

    # 1. PDFs obrigatorios
    src_final_pdf = repo_root / "Report" / "Grupo_Guilherme_Final_Report.pdf"
    src_specs_pdf = repo_root / "Report" / "Technical_Specifications.pdf"
    if not src_final_pdf.exists() or not src_specs_pdf.exists():
        raise FileNotFoundError(
            "PDFs obrigatorios nao encontrados em Report/. Compile Grupo_Guilherme_Final_Report.pdf e Technical_Specifications.pdf primeiro."
        )

    dst_final_pdf = report_dir / f"{team_id}_Final_Report.pdf"
    dst_specs_pdf = report_dir / "Technical_Specifications.pdf"
    shutil.copy2(src_final_pdf, dst_final_pdf)
    shutil.copy2(src_specs_pdf, dst_specs_pdf)

    video_candidates = list((repo_root / "Video").glob("*.mp4")) if (repo_root / "Video").exists() else []
    if not sem_video and (len(video_candidates) != 1 or video_candidates[0].stat().st_size == 0):
        raise FileNotFoundError("Entrega final exige exatamente um MP4 nao vazio em Video/.")

    # 2. Codigo fonte completo
    copy_clean_code(repo_root, code_dir)

    # 3. Video obrigatorio (a integridade audiovisual deve ser conferida pelo grupo).
    if not sem_video:
        shutil.copy2(video_candidates[0], video_dir / f"{team_id}_Demo_Video.mp4")

    # 4. README geral, com caminhos relativos a raiz da submissao.
    (staging_dir / "README.md").write_text(
        f"# Edge Safety Co-Pilot — {team_id.replace(chr(95), chr(32))}\n\n"
        "Equipe: DIOGO ABREU DA SILVA (2025009690); GUILHERME GAMA (2026008473); IGOR DA SILVA DIAS (2024003736); JONNY MARCUS SANTOS MILITAO (2024011970).\n\n"
        "Disciplina: IESTI05 — MACHINE LEARNING SYSTEMS ENGENEERING. Arduino UNO Q, MQ-2, HC-SR04, LEDs e buzzer.\n\n"
        "Documentacao, dependencias, instalacao, uso, limitacoes e creditos: [Code/README.md](Code/README.md).\n\n"
        f"Relatorio: [Report/{team_id}_Final_Report.pdf](Report/{team_id}_Final_Report.pdf).\n\n"
        "Especificacoes: [Report/Technical_Specifications.pdf](Report/Technical_Specifications.pdf).\n\n"
        +( "Vídeo demonstrativo: pendente neste pacote de conferência.\n" if sem_video else f"Demonstração: [Video/{team_id}_Demo_Video.mp4](Video/{team_id}_Demo_Video.mp4).\n"),
        encoding="utf-8",
    )

    # 5. Gerar ZIP final
    zip_path = dist_dir / f"{pkg_name}{'_sem_video' if sem_video else ''}.zip"
    if zip_path.exists():
        zip_path.unlink()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(staging_dir.rglob("*")):
            if file_path.is_file():
                arcname = Path(pkg_name) / file_path.relative_to(staging_dir)
                zf.write(file_path, arcname.as_posix())

    # 6. Validar integridade do ZIP gerado
    with zipfile.ZipFile(zip_path, "r") as zf:
        bad = zf.testzip()
        if bad is not None:
            raise RuntimeError(f"Arquivo corrompido no ZIP: {bad}")
        names = set(zf.namelist())
        expected_required = {
            f"{pkg_name}/README.md",
            f"{pkg_name}/Report/{team_id}_Final_Report.pdf",
            f"{pkg_name}/Report/Technical_Specifications.pdf",
            f"{pkg_name}/Code/main.py",
            f"{pkg_name}/Code/hardware.py",
            f"{pkg_name}/Code/inference.py",
            f"{pkg_name}/Code/utils.py",
            f"{pkg_name}/Code/sketch/sketch.ino",
        }
        if not sem_video:
            expected_required.add(f"{pkg_name}/Video/{team_id}_Demo_Video.mp4")
        missing = sorted(expected_required - names)
        if missing:
            raise RuntimeError(f"Estrutura obrigatoria incompleta no ZIP: {missing}")

    return zip_path


def main() -> None:
    parser = argparse.ArgumentParser(description="Monta o pacote ZIP de submissao do Edge Safety Co-Pilot.")
    parser.add_argument("--team-id", default="Grupo_Guilherme", help="Identificação do grupo")
    parser.add_argument("--project-slug", default="edge_safety_copilot", help="Slug do projeto no nome do ZIP")
    parser.add_argument("--sem-video", action="store_true", help="Gera pacote de conferência, não a entrega definitiva")
    args = parser.parse_args()

    repo_root = Path(__file__).resolve().parent.parent
    zip_path = build_package(repo_root, args.team_id, args.project_slug, args.sem_video)
    size_mb = round(zip_path.stat().st_size / (1024.0 * 1024.0), 2)
    print(f"Pacote validado e gerado com sucesso: {zip_path} ({size_mb} MB)")


if __name__ == "__main__":
    main()
