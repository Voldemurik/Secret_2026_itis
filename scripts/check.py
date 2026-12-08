import argparse
from datetime import date, datetime, timezone, timedelta
import ast
import hashlib
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
START_DATE = date(2026, 12, 7)
END_DATE = date(2026, 12, 20)
COURSE_TZ = timezone(timedelta(hours=5))

def calendar(value):
    day = date.fromisoformat(value)
    if day.isoformat() != value or not START_DATE <= day <= END_DATE:
        raise ValueError('Дата вне периода задания (07–20 декабря 2026).')
    if day > datetime.now(COURSE_TZ).date():
        raise ValueError('Дата не может быть в будущем.')
    return day.isoformat(), day.isoweekday()

def assignment(root):
    path = root / 'assignment.json'
    if path.is_symlink():
        raise ValueError('assignment.json не должен быть ссылкой')
    data = json.loads(path.read_text(encoding='utf-8'))
    if not isinstance(data, dict) or set(data) != {'date', 'weekday'} or type(data['date']) is not str or type(data['weekday']) is not int:
        raise ValueError('Неверная структура assignment.json')
    day, weekday = calendar(data['date'])
    if data['weekday'] != weekday:
        raise ValueError('Неверный день недели')
    return day, weekday
LICENSES = [('MIT', 'простая разрешительная лицензия с сохранением уведомления'), ('Apache-2.0', 'разрешительная лицензия с явным патентным грантом и условиями уведомлений'), ('GPL-3.0-only', 'распространение производных программ под GPL-3.0')]
QUESTIONS = json.loads((ROOT / 'scripts/questions.json').read_text(encoding='utf-8'))
FILES = tuple(dict.fromkeys(q['file'] for q in QUESTIONS))


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def variant(owner, day, weekday):
    owner = owner.strip().lower()
    seed = digest(f'{owner}|{day}|{weekday}')
    lic, condition = LICENSES[int(seed[:8], 16) % len(LICENSES)]
    selected = {}
    for path in FILES:
        pool = [q for q in QUESTIONS if q['file'] == path]
        selected[path] = sorted(sorted(pool, key=lambda q: digest(f"{seed}|{q['id']}"))[:2], key=lambda q: q['id'])
    return owner, lic, condition, selected


def tokens(answers):
    return '|'.join(f'{q}={answers[q]}' for q in sorted(answers))


def branch_name(owner):
    return f'release-{owner.strip().lower()}'


def identity(owner, lic, answers, day, weekday):
    code = digest(f'{owner}|{day}|{tokens(answers)}')
    return branch_name(owner), f'audit_{code[8:16]}.txt', digest(f'{lic}|{code}|{weekday}|{tokens(answers)}')


def glossary(text, questions):
    # One dedicated block; no alternate IDs, duplicates or lists of answers.
    lines = text.splitlines()
    starts = [i for i, line in enumerate(lines) if line == '## Глоссарий']
    if len(starts) != 1:
        return {}, False
    block = []
    for line in lines[starts[0]+1:]:
        if re.match(r'^#{1,2}\s', line):
            break
        if line.strip():
            block.append(line)
    expected = {q['id']: q for q in questions}
    answers = {}
    valid = len(block) == len(expected)
    for line in block:
        match = re.fullmatch(r'- ([0-9]{3}): ([A-Za-z0-9]+(?:-[A-Za-z0-9]+)*)', line)
        if not match:
            valid = False
            continue
        qid, term = match.groups()
        term = term.upper()
        if qid not in expected or qid in answers:
            valid = False
            continue
        answers[qid] = term
        if digest(f'{qid}|{term}') != expected[qid]['hash']:
            valid = False
    return answers, valid and set(answers) == set(expected)


def check(owner, branch=None, attempts=None, first_date=None):
    calendar_ok = False
    try:
        day, weekday = assignment(ROOT)
        calendar_ok = first_date is None or day == first_date
        if not calendar_ok:
            print('Дата не совпадает с первой подтверждённой попыткой.')
    except (OSError, ValueError, TypeError) as exc:
        print('Календарь:', exc)
        day = datetime.now(COURSE_TZ).date().isoformat()
        weekday = date.fromisoformat(day).isoweekday()
    owner, lic, condition, selected = variant(owner, day, weekday)
    results = {}
    def read(name):
        p = ROOT / name
        return p.read_text(encoding='utf-8', errors='replace') if p.is_file() and not p.is_symlink() else ''
    def add(name, ok):
        results[name] = bool(ok)
    if branch is None:
        branch = subprocess.check_output(['git', 'branch', '--show-current'], cwd=ROOT, text=True).strip()
    print('Условие заказчика:', condition)
    answers = {}
    for path, questions in selected.items():
        terms, ok = glossary(read(path), questions)
        answers.update(terms)
        add('glossary:' + path, ok)
    terms_ok = calendar_ok and all(results.values())
    add('calendar', calendar_ok)
    expected_branch, name, audit = identity(owner, lic, answers, day, weekday)
    add('branch', branch == expected_branch)
    if not terms_ok:
        print('Audit: окончательная проверка после заполнения всех глоссариев.')
    r = read('README.md')
    add('README', all(re.search(r'^#{1,6}\s+'+s+r'\s*$', r, re.M | re.I) for s in ('Описание', 'Запуск', 'Лицензирование', 'Зависимости')))
    text = read('LICENSE')
    signatures = {'MIT': ('Permission is hereby granted', 'THE SOFTWARE IS PROVIDED'), 'Apache-2.0': ('Apache License', 'Version 2.0', 'Grant of Patent License'), 'GPL-3.0-only': ('GNU GENERAL PUBLIC LICENSE', 'Version 3', 'TERMS AND CONDITIONS')}
    add('LICENSE', all(s in text for s in signatures[lic]) and len(text) > 900)
    for path, headings in {
        'CONTRIBUTING.md': ('Изменения', 'Проверки'),
        'CODE_OF_CONDUCT.md': ('Правила', 'Ответственность'),
        '.gitverse/SECURITY.md': ('Сообщение об уязвимости', 'Утечка секрета'),
    }.items():
        body = read(path)
        add(path, all(re.search(r'^#{1,6}\s+'+s+r'\s*$', body, re.M | re.I) for s in headings) and len(body.strip()) >= 150)
    add('gitignore', '.env' in read('.gitignore').splitlines())
    try:
        tree = ast.parse(read('config.py'))
        expected = ast.parse('import os\nAPI_TOKEN = os.getenv("API_TOKEN")')
        safe = ast.dump(tree) == ast.dump(expected)
    except SyntaxError:
        safe = False
    add('config', safe)
    add('requirements', [s.strip() for s in read('requirements.txt').splitlines() if s.strip() and not s.lstrip().startswith('#')] == ['requests==2.32.5'])
    add('personal', terms_ok and read(name).strip() == audit)
    baseline = {'START.md', '.gitverse/workflows/smartclass.yml', 'scripts/check.py', 'scripts/questions.json', 'app.py', 'config.py', 'requirements.txt', 'third_party/source.md'}
    allowed = baseline | set(FILES) | {'LICENSE', '.gitignore', 'assignment.json', name}
    tracked = set(subprocess.check_output(['git', 'ls-files', '-z'], cwd=ROOT).decode().split('\0')) - {''}
    extra = sorted(tracked - allowed)
    for key, ok in results.items():
        print(('PASS' if ok else 'FAIL') + ' ' + key)
    print('Лишние файлы:', json.dumps(extra, ensure_ascii=False))
    file_penalty = 2 * len(extra)
    print('Потенциальный штраф за лишние файлы итоговой версии:', min(100, file_penalty), 'HP')
    hp = None
    if attempts is not None:
        hp = max(0, 100 - file_penalty - 2 * max(0, attempts - 10))
        print('HP:', hp, '/ 100')
        print('Потолок оценки:', round(5 * hp / 100, 2), '/ 5')
    else:
        print('Первые 10 отправок бесплатны; HP по попыткам рассчитывает преподаватель.')
    print('Автопроверки:', sum(results.values()), '/', len(results))
    print('RESULT_JSON=' + json.dumps({'checks':results, 'extra':extra, 'file_penalty':min(100,file_penalty), 'attempts':attempts, 'hp':hp, 'date':day, 'weekday':weekday, 'calendar_verified_against_history':first_date is not None and calendar_ok}, ensure_ascii=False))
    return 0 if all(results.values()) and not extra else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--owner', required=True)
    parser.add_argument('--branch', default=None)
    parser.add_argument('--date', help='Date of first submission, YYYY-MM-DD (questions mode)')
    parser.add_argument('--first-date', help='Teacher: verified date of first submission')
    parser.add_argument('--questions', action='store_true', help='Show your definitions without answers')
    parser.add_argument('--attempts', type=int, default=None, help='Teacher: verified number of submissions')
    args = parser.parse_args()
    if args.attempts is not None and args.attempts < 0:
        parser.error('attempts must be nonnegative')
    if args.questions:
        try:
            day, weekday = calendar(args.date) if args.date else assignment(ROOT)
        except (OSError, ValueError, TypeError) as exc:
            parser.error(str(exc))
        _, _, condition, selected = variant(args.owner, day, weekday)
        print('Условие заказчика:', condition)
        for path, questions in selected.items():
            print('\n' + path)
            for q in questions:
                print(q['id'] + ': ' + q['question'])
    else:
        raise SystemExit(check(args.owner, args.branch, args.attempts, args.first_date))
