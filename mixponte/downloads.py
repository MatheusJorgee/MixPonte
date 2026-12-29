"""A lista de origem em texto e em planilha."""
import csv
import io
import re

from .i18n import english, t


def mss(seconds):
    return f"{seconds // 60}:{seconds % 60:02d}"


def cell(text):
    """Texto de uma célula; com apóstrofo quando o Excel leria uma fórmula."""
    text = " ".join(text.split())
    return re.sub(r"""(^|[,;])([\s"']*)(?=[=+\-@＝＋－＠])""", r"\1\2'", text)  # também depois de vírgula, que separa colunas em algumas planilhas


def write_csv(tracks):
    """BOM para o Excel mostrar os acentos; em português separa com ponto e vírgula, em inglês com vírgula."""
    out = io.StringIO()
    rows = csv.writer(out, delimiter="," if english() else ";")
    rows.writerow([t("Artista"), t("Música"), t("Duração")])
    rows.writerows([cell(", ".join(track.artists)), cell(track.title), mss(track.seconds) if track.seconds else ""] for track in tracks)
    return "\ufeff" + out.getvalue()
