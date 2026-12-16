"""Feriados nacionais e datas comemorativas brasileiras (cálculo local, sem API)."""

from datetime import date, timedelta


def easter(year):
    a = year % 19
    b, c = divmod(year, 100)
    d, e = divmod(b, 4)
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i, k = divmod(c, 4)
    m = (32 + 2 * e + 2 * i - h - k) % 7
    n = (a + 11 * h + 22 * m) // 451
    month, day = divmod(h + m - 7 * n + 114, 31)
    return date(year, month, day + 1)


def nth_weekday(year, month, weekday, n):
    d = date(year, month, 1)
    d += timedelta(days=(weekday - d.weekday()) % 7)
    return d + timedelta(weeks=n - 1)


def last_weekday(year, month, weekday):
    d = date(year + (month == 12), month % 12 + 1, 1) - timedelta(days=1)
    return d - timedelta(days=(d.weekday() - weekday) % 7)


def brazilian_dates(year):
    e = easter(year)
    items = [
        (date(year, 1, 1), "Confraternização Universal", "feriado"),
        (e - timedelta(days=48), "Carnaval (segunda)", "ponto"),
        (e - timedelta(days=47), "Carnaval", "ponto"),
        (e - timedelta(days=2), "Sexta-feira Santa", "feriado"),
        (e, "Páscoa", "comemorativa"),
        (date(year, 4, 21), "Tiradentes", "feriado"),
        (date(year, 5, 1), "Dia do Trabalhador", "feriado"),
        (e + timedelta(days=60), "Corpus Christi", "ponto"),
        (date(year, 9, 7), "Independência do Brasil", "feriado"),
        (date(year, 10, 12), "Nossa Senhora Aparecida / Dia das Crianças", "feriado"),
        (date(year, 11, 2), "Finados", "feriado"),
        (date(year, 11, 15), "Proclamação da República", "feriado"),
        (date(year, 11, 20), "Dia Nacional de Zumbi e da Consciência Negra", "feriado"),
        (date(year, 12, 25), "Natal", "feriado"),
        # Datas comemorativas relevantes para marketing
        (date(year, 3, 8), "Dia Internacional da Mulher", "comemorativa"),
        (date(year, 3, 15), "Dia do Consumidor", "comemorativa"),
        (nth_weekday(year, 5, 6, 2), "Dia das Mães", "comemorativa"),
        (date(year, 6, 12), "Dia dos Namorados", "comemorativa"),
        (date(year, 6, 24), "São João", "comemorativa"),
        (nth_weekday(year, 8, 6, 2), "Dia dos Pais", "comemorativa"),
        (date(year, 9, 15), "Dia do Cliente", "comemorativa"),
        (date(year, 10, 15), "Dia do Professor", "comemorativa"),
        (last_weekday(year, 11, 4), "Black Friday", "comemorativa"),
        (date(year, 12, 31), "Véspera de Ano Novo", "comemorativa"),
    ]
    return sorted(items)
