"""Template helpers of the sudoku section (the settings block lives here so `core` views stay untouched)."""
import hashlib
from zoneinfo import ZoneInfo

from django import template
from django.conf import settings
from django.contrib.staticfiles import finders
from django.templatetags.static import static
from django.utils import timezone

from .. import services

register = template.Library()
_versions = {}

KIND_ROWS = (
    ("highlight_errors", "Подсветка ошибок", "Неверная цифра краснеет сразу при вводе."),
    ("check_board", "Проверить поле", "Показывает все неверные цифры на поле."),
    ("reveal_cell", "Открыть клетку", "Ставит правильную цифру в выбранную клетку."),
    ("next_step", "Следующий шаг", "Первое нажатие — техника и область, второе — клетка и цифра."),
    ("auto_notes", "Автозаметки", "Заполняет возможные цифры во всех пустых клетках."),
)
COMFORT_ROWS = (
    ("auto_remove_notes", "Автоудаление заметок", "Поставил цифру — она убирается из заметок её строки, столбца и "
                                                  "квадрата. Отмена хода возвращает и заметки."),
    ("auto_complete", "Автозавершение", "Когда у каждой пустой клетки осталась одна возможная цифра, над цифрами "
                                        "появляется кнопка «Заполнить остальное». Верно ли поле, она не проверяет."),
)


@register.inclusion_tag("sudoku/_settings_block.html", takes_context=True)
def sudoku_settings_block(context):
    row = services.get_settings(context["request"].user)
    rows = lambda group: [(name, label, hint, getattr(row, name)) for name, label, hint in group]   # noqa: E731
    return {"row": row, "kinds": rows(KIND_ROWS), "comforts": rows(COMFORT_ROWS)}


@register.simple_tag
def sudoku_asset(path):
    """Static URL with the file hash: the service worker serves /static/ from its cache, a new version needs a new URL."""
    if path not in _versions or settings.DEBUG:
        found = finders.find(path)
        _versions[path] = hashlib.md5(open(found, "rb").read()).hexdigest()[:10] if found else ""
    return static(path) + (f"?v={_versions[path]}" if _versions[path] else "")


@register.filter
def sdk_time(ms):
    """Milliseconds → «12:05» / «1:02:05»."""
    seconds = int(ms or 0) // 1000
    hours, minutes, seconds = seconds // 3600, seconds % 3600 // 60, seconds % 60
    return f"{hours}:{minutes:02d}:{seconds:02d}" if hours else f"{minutes}:{seconds:02d}"


@register.filter
def sdk_local(moment):
    """A datetime in the sudoku time zone (the site itself runs in UTC).

    Naive on purpose: the `date` filter turns an aware value back into the site's zone before it formats it.
    """
    return timezone.make_naive(moment, ZoneInfo(settings.SUDOKU_TZ)) if moment else moment


@register.filter
def sdk_clock(seconds):
    """Seconds → «12:05»; «—» for nothing."""
    from ..reports import clock
    return clock(seconds)
