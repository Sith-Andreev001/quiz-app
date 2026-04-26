from flask import Flask, render_template, request, session, redirect, flash, g
from datetime import datetime, timedelta
import random
import time
import json
import os
from questions import QUESTIONS, DIFFICULTY_LEVELS

app = Flask(__name__)
app.secret_key = 'ваш_секретный_ключ'
app.config['UPLOAD_FOLDER'] = 'static/images'
app.config['QUESTION_HISTORY_FILE'] = 'question_history.json'
app.config['SESSION_HISTORY_SIZE'] = 10  # Хранить историю за 10 сессий
app.config['QUIZ_TIME_LIMIT'] = 120  # 2 минуты на все вопросы

USERS_FILE = 'users.json'


def save_user_result(first_name, last_name, score, time_taken):
    """Сохраняет результат пользователя, заменяя худшую попытку при лимите"""
    users = load_users()
    user_found = False

    # Получаем текущее время с миллисекундами
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M:%S.%f")[:-3]

    # Создаём новую попытку
    new_attempt = {
        'date': current_time,
        'score': score,
        'time_taken': round(time_taken, 3),
        'time_ms': time_taken
    }

    # Ищем пользователя
    for user in users:
        if user['first_name'] == first_name and user['last_name'] == last_name:
            user_found = True
            if 'all_attempts' not in user:
                user['all_attempts'] = []

            # Если попыток < 10 - просто добавляем
            if len(user['all_attempts']) < 10:
                user['all_attempts'].append(new_attempt)
            else:
                # Находим худшую попытку (min score, max time)
                worst_index = min(
                    range(len(user['all_attempts'])),
                    key=lambda i: (
                        user['all_attempts'][i]['score'],
                        -user['all_attempts'][i]['time_ms']
                    )
                )
                # Всегда заменяем худшую попытку на новую
                user['all_attempts'][worst_index] = new_attempt

            break

    # Если пользователь не найден - создаём нового
    if not user_found:
        new_user = {
            'first_name': first_name,
            'last_name': last_name,
            'all_attempts': [new_attempt]
        }
        users.append(new_user)

    # Сохраняем изменения
    save_users(users)


@app.route('/start_quiz')
def start_quiz():
    if 'user_name' not in session:
        return redirect('/login')

    # Получаем вопросы для викторины
    questions = get_session_questions()

    # Инициализируем сессию для викторины
    session['questions'] = questions
    session['current'] = 0
    session['score'] = 0
    session['start_time'] = time.time()  # Фиксируем время начала

    return redirect('/quiz')


def load_question_history():
    """Загружает историю вопросов из файла"""
    if os.path.exists(app.config['QUESTION_HISTORY_FILE']):
        with open(app.config['QUESTION_HISTORY_FILE'], 'r') as f:
            try:
                return json.load(f)
            except json.JSONDecodeError:
                return {'sessions': [], 'current_session': 0}
    return {'sessions': [], 'current_session': 0}


def save_question_history(history):
    """Сохраняет историю вопросов в файл"""
    with open(app.config['QUESTION_HISTORY_FILE'], 'w') as f:
        json.dump(history, f, indent=2)


def get_session_key():
    """Генерирует уникальный ключ для сессии"""
    return f"session_{datetime.now().strftime('%Y%m%d_%H%M%S')}_{random.randint(1000, 9999)}"


def get_recent_sessions_questions(history, num_sessions=5):
    """Возвращает вопросы из последних N сессий"""
    recent_questions = set()

    # Берем последние num_sessions сессий
    recent_sessions = history['sessions'][-num_sessions:] if history['sessions'] else []

    for session in recent_sessions:
        recent_questions.update(session.get('questions', []))

    return recent_questions


def add_new_session(history, questions):
    """Добавляет новую сессию в историю"""
    session_data = {
        'key': get_session_key(),
        'timestamp': datetime.now().isoformat(),
        'questions': [q['id'] for q in questions]
    }

    history['sessions'].append(session_data)

    # Ограничиваем количество хранимых сессий (оставляем последние 10 для надежности)
    if len(history['sessions']) > 10:
        history['sessions'] = history['sessions'][-10:]

    return history


def select_questions_with_exclusion(available_questions, excluded_questions, required_counts):
    """Выбирает вопросы, исключая указанные, с точным соблюдением последовательности сложностей"""
    selected = []

    # Фильтруем доступные вопросы, исключая использованные
    filtered_available = {
        'easy': [q for q in available_questions['easy'] if q['id'] not in excluded_questions],
        'medium': [q for q in available_questions['medium'] if q['id'] not in excluded_questions],
        'hard': [q for q in available_questions['hard'] if q['id'] not in excluded_questions]
    }

    # Функция для выбора вопроса с приоритетом по сложности
    def select_question_by_difficulty(difficulty):
        if filtered_available[difficulty]:
            return random.choice(filtered_available[difficulty])
        # Если нет доступных вопросов этой сложности, ищем в общем пуле
        for q in available_questions[difficulty]:
            if q['id'] not in excluded_questions:
                return q
        return None

    # ТОЧНАЯ ПОСЛЕДОВАТЕЛЬНОСТЬ: 4 легких, 4 средних, 2 сложных
    # Сначала выбираем 4 легких вопроса
    for _ in range(required_counts['easy']):
        q = select_question_by_difficulty('easy')
        if q:
            selected.append(q)
            # Удаляем выбранный вопрос из доступных
            if q in filtered_available['easy']:
                filtered_available['easy'].remove(q)
            if q in available_questions['easy']:
                available_questions['easy'].remove(q)
        else:
            print(f"Предупреждение: Не удалось найти достаточное количество легких вопросов")

    # Затем выбираем 4 средних вопроса
    for _ in range(required_counts['medium']):
        q = select_question_by_difficulty('medium')
        if q:
            selected.append(q)
            # Удаляем выбранный вопрос из доступных
            if q in filtered_available['medium']:
                filtered_available['medium'].remove(q)
            if q in available_questions['medium']:
                available_questions['medium'].remove(q)
        else:
            print(f"Предупреждение: Не удалось найти достаточное количество средних вопросов")

    # Наконец выбираем 2 сложных вопроса
    for _ in range(required_counts['hard']):
        q = select_question_by_difficulty('hard')
        if q:
            selected.append(q)
            # Удаляем выбранный вопрос из доступных
            if q in filtered_available['hard']:
                filtered_available['hard'].remove(q)
            if q in available_questions['hard']:
                available_questions['hard'].remove(q)
        else:
            print(f"Предупреждение: Не удалось найти достаточное количество сложных вопросов")

    return selected


def get_session_questions():
    """Получает вопросы для текущей сессии с исключением вопросов из последних 5 сессий"""
    # Загружаем историю
    history = load_question_history()

    # Получаем вопросы из последних 5 сессий для исключения
    excluded_questions = get_recent_sessions_questions(history, app.config['SESSION_HISTORY_SIZE'])

    # Создаем структуру доступных вопросов
    available_questions = {
        'easy': [],
        'medium': [],
        'hard': []
    }

    # Заполняем доступные вопросы
    for topic in QUESTIONS:
        for q in QUESTIONS[topic]:
            question_id = f"{topic}_{q['question']}"
            question_data = {
                **q,
                "topic": topic,
                "points": DIFFICULTY_LEVELS[q['difficulty']]['points'],
                "id": question_id
            }
            available_questions[q['difficulty']].append(question_data)

    # Требуемое распределение вопросов по сложности: 4 легких, 4 средних, 2 сложных
    required_counts = {'easy': 4, 'medium': 4, 'hard': 2}

    # Пытаемся выбрать вопросы, исключая использованные в последних сессиях
    selected_questions = select_questions_with_exclusion(
        available_questions, excluded_questions, required_counts
    )

    # Если не удалось набрать достаточно вопросов, ослабляем ограничения
    if len(selected_questions) < 10:
        missing = 10 - len(selected_questions)
        print(f"Не удалось найти {missing} уникальных вопросов. Используем вопросы из истории.")

        # Определяем, каких вопросов не хватает по сложности
        current_counts = {'easy': 0, 'medium': 0, 'hard': 0}
        for q in selected_questions:
            current_counts[q['difficulty']] += 1

        # Добираем недостающие вопросы (даже если они были в истории)
        for difficulty, required in required_counts.items():
            while current_counts[difficulty] < required and available_questions[difficulty]:
                q = random.choice(available_questions[difficulty])
                selected_questions.append(q)
                available_questions[difficulty].remove(q)
                current_counts[difficulty] += 1

    # Если все еще недостаточно вопросов, используем любые из базы
    if len(selected_questions) < 10:
        print("Используем резервные вопросы из базы")
        # Собираем все оставшиеся вопросы по сложностям
        for difficulty in ['easy', 'medium', 'hard']:
            for topic in QUESTIONS:
                for q in QUESTIONS[topic]:
                    if q['difficulty'] == difficulty and len(selected_questions) < 10:
                        question_id = f"{topic}_{q['question']}"
                        # Проверяем, нет ли уже этого вопроса в выбранных
                        if not any(sq['id'] == question_id for sq in selected_questions):
                            selected_questions.append({
                                **q,
                                "topic": topic,
                                "points": DIFFICULTY_LEVELS[q.get('difficulty', 'medium')]['points'],
                                "id": question_id
                            })

    # Сохраняем новую сессию в историю
    history = add_new_session(history, selected_questions)
    save_question_history(history)

    # ВОЗВРАЩАЕМ ВОПРОСЫ В ПОСЛЕДОВАТЕЛЬНОСТИ: 4 легких, 4 средних, 2 сложных
    # Группируем по сложности
    easy_questions = [q for q in selected_questions if q['difficulty'] == 'easy'][:4]
    medium_questions = [q for q in selected_questions if q['difficulty'] == 'medium'][:4]
    hard_questions = [q for q in selected_questions if q['difficulty'] == 'hard'][:2]

    # Объединяем в правильной последовательности
    final_questions = easy_questions + medium_questions + hard_questions

    return final_questions


def load_users():
    """Загружает пользователей из JSON-файла с обработкой ошибок"""
    if not os.path.exists(USERS_FILE):
        return []

    try:
        with open(USERS_FILE, 'r', encoding='utf-8') as f:
            # Проверяем, не пустой ли файл
            if os.stat(USERS_FILE).st_size == 0:
                return []
            return json.load(f)
    except (json.JSONDecodeError, IOError) as e:
        print(f"Ошибка загрузки файла: {e}")
        return []


def save_users(users):
    """Сохраняет пользователей в JSON-файл с обработкой ошибок"""
    try:
        with open(USERS_FILE, 'w', encoding='utf-8') as f:
            json.dump(users, f, ensure_ascii=False, indent=2)
    except IOError as e:
        print(f"Ошибка сохранения файла: {e}")


def find_user(first_name, last_name):
    """Ищет пользователя по имени и фамилии"""
    users = load_users()
    for user in users:
        if user['first_name'] == first_name and user['last_name'] == last_name:
            return user
    return None


@app.route('/')
def index():
    if 'user_name' not in session:
        return redirect('/login')

    current_date = datetime.now().strftime("%d.%m.%Y %H:%M")
    return render_template('index.html',
                           user_name=session['user_name'],
                           current_date=current_date)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()

        if not first_name or not last_name:
            flash('Пожалуйста, заполните все поля', 'error')
            return redirect('/login')

        user = find_user(first_name, last_name)
        if user:
            session['user_name'] = f"{first_name} {last_name}"
            flash('Вход выполнен успешно!', 'success')
            return redirect('/')
        else:
            flash('Пользователь не найден. Зарегистрируйтесь.', 'error')
            return redirect('/register')

    return render_template('login.html')


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        first_name = request.form.get('first_name', '').strip()
        last_name = request.form.get('last_name', '').strip()

        if not first_name or not last_name:
            flash('Пожалуйста, заполните все поля', 'error')
            return redirect('/register')

        # Загружаем пользователей с обработкой ошибок
        users = load_users()

        # Проверяем существование пользователя
        existing_user = next((u for u in users if u['first_name'] == first_name and u['last_name'] == last_name), None)
        if existing_user:
            flash('Пользователь уже существует', 'error')
            return redirect('/login')

        # Добавляем нового пользователя
        new_user = {
            'first_name': first_name,
            'last_name': last_name,
            'registered_at': datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        }
        users.append(new_user)

        # Сохраняем с обработкой ошибок
        save_users(users)

        session['user_name'] = f"{first_name} {last_name}"
        flash('Регистрация успешна!', 'success')
        return redirect('/')

    return render_template('register.html')


@app.route('/logout')
def logout():
    session.pop('user_name', None)
    flash('Вы успешно вышли из системы', 'success')
    return redirect('/login')


@app.route('/quiz', methods=['GET', 'POST'])
def quiz():
    if 'user_name' not in session:
        return redirect('/login')

    # Проверяем, начата ли викторина
    if 'start_time' not in session:
        return redirect('/start_quiz')

    # Проверяем, не истекло ли время
    elapsed = time.time() - session['start_time']
    if elapsed > app.config['QUIZ_TIME_LIMIT']:
        return redirect('/timeout')

    if request.method == 'POST':
        selected = int(request.form.get('answer', -1))
        current_question = session['questions'][session['current']]
        current_question['user_answer'] = selected

        if selected == current_question['answer']:
            session['score'] += current_question.get('points', 1)

        session['current'] += 1

    if session['current'] >= len(session['questions']):
        return redirect('/result')

    # Рассчитываем оставшееся время
    remaining = max(0, app.config['QUIZ_TIME_LIMIT'] - int(elapsed))

    question = session['questions'][session['current']]
    return render_template('quiz.html',
                           question=question,
                           remaining_time=remaining)


@app.route('/timeout')
def timeout():
    return render_template('timeout.html')


@app.route('/result')
def result():
    if 'user_name' not in session:
        return redirect('/login')

    # Проверяем, начата ли викторина
    if 'start_time' not in session:
        return redirect('/start_quiz')

    # Рассчитываем время прохождения
    time_taken = time.time() - session['start_time']
    score = session.get('score', 0)
    total = sum(q.get('points', 1) for q in session.get('questions', []))
    questions = session.get('questions', [])

    # Получаем имя пользователя и сохраняем результат
    first_name, last_name = session['user_name'].split(' ', 1)
    save_user_result(first_name, last_name, score, time_taken)

    # Получаем статистику пользователя
    user_stats = get_user_stats(first_name, last_name)

    # Получаем таблицу лидеров (только топ-10)
    leaderboard = get_leaderboard()[:10]

    question_results = []
    for i, q in enumerate(questions):
        user_answer = q.get('user_answer', -1)
        is_correct = user_answer == q['answer']

        question_results.append({
            'question': q['question'],
            'topic': q['topic'],
            'options': q['options'],
            'correct_answer': q['options'][q['answer']],
            'user_answer': q['options'][user_answer] if user_answer != -1 else "Не отвечено",
            'is_correct': is_correct
        })

    # Очищаем данные викторины после показа результатов
    session.pop('questions', None)
    session.pop('current', None)
    session.pop('score', None)
    session.pop('start_time', None)

    return render_template('result.html',
                           score=score,
                           total=total,
                           time_taken=int(time_taken),
                           questions=question_results,
                           leaderboard=leaderboard,
                           user_stats=user_stats)


@app.route('/leaderboard')
def leaderboard():
    if 'user_name' not in session:
        return redirect('/login')

    # Получаем полную таблицу лидеров без ограничений
    full_leaderboard = get_leaderboard()
    first_name, last_name = session['user_name'].split(' ', 1)
    user_stats = get_user_stats(first_name, last_name)

    return render_template('leaderboard.html',
                           leaderboard=full_leaderboard,
                           user_name=session['user_name'],
                           user_stats=user_stats)


def get_leaderboard():
    """Возвращает таблицу лидеров с улучшенным распределением мест"""
    users = load_users()
    all_attempts = []

    for user in users:
        if 'all_attempts' in user:
            for attempt in user['all_attempts']:
                # Для совместимости со старыми записями
                time_value = attempt.get('time_ms', attempt.get('time_taken', 0))

                all_attempts.append({
                    'name': f"{user['first_name']} {user['last_name']}",
                    'score': attempt['score'],
                    'time': round(float(time_value), 3),
                    'date': attempt['date']
                })

    # Сортируем по баллам (убыв.) и времени (возр.), но с учетом весов
    sorted_attempts = sorted(
        all_attempts,
        key=lambda x: (
            -x['score'],  # Основной критерий - количество баллов
            x['time'] / (x['score'] + 1)  # Вторичный критерий - время на балл
        )
    )

    # Добавляем места с улучшенной логикой распределения
    leaderboard = []
    prev_score = None
    prev_time_per_point = None
    current_place = 0
    skip_places = 0

    for attempt in sorted_attempts:
        # Рассчитываем время на один балл (чтобы учитывать эффективность)
        time_per_point = attempt['time'] / (attempt['score'] + 1)

        # Если отличается и балл, и эффективность - увеличиваем место
        if attempt['score'] != prev_score or abs(time_per_point - prev_time_per_point) > 0.5:
            current_place += 1 + skip_places
            skip_places = 0
        else:
            skip_places += 1

        leaderboard.append({
            'place': current_place,
            'name': attempt['name'],
            'score': attempt['score'],
            'time': attempt['time'],
            'date': attempt['date'],
            'efficiency': round(time_per_point, 2)
        })

        prev_score = attempt['score']
        prev_time_per_point = time_per_point

    return leaderboard


@app.route('/submit_answer', methods=['POST'])
def submit_answer():
    if 'user_name' not in session or 'questions' not in session:
        return redirect('/')

    # Получаем данные из формы
    selected = int(request.form.get('answer', -1))
    current_question = session['questions'][session['current']]
    current_question['user_answer'] = selected

    # Обновляем счет
    if selected == current_question['answer']:
        session['score'] += current_question.get('points', 1)

    # Переходим к следующему вопросу или завершаем
    session['current'] += 1
    if session['current'] >= len(session['questions']):
        # Сохраняем результат
        time_taken = time.time() - session['start_time']
        first_name, last_name = session['user_name'].split(' ', 1)
        save_user_result(first_name, last_name, session['score'], time_taken)
        return redirect('/result')

    return redirect('/quiz')


def get_user_stats(first_name, last_name):
    """Возвращает статистику конкретного пользователя"""
    users = load_users()
    for user in users:
        if user['first_name'] == first_name and user['last_name'] == last_name:
            if 'all_attempts' not in user or not user['all_attempts']:
                return {
                    'total_attempts': 0,
                    'best_score': 0,
                    'best_time': 0,
                    'average_score': 0,
                    'last_attempts': []
                }

            # Находим лучший результат (максимальный балл, минимальное время при одинаковых баллах)
            best_attempt = max(user['all_attempts'],
                               key=lambda x: (x['score'], -x.get('time_ms', x['time_taken'])))

            stats = {
                'total_attempts': len(user['all_attempts']),
                'best_score': best_attempt['score'],
                'best_time': round(best_attempt.get('time_ms', best_attempt['time_taken']), 3),
                'average_score': sum(a['score'] for a in user['all_attempts']) / len(user['all_attempts']),
                'last_attempts': user['all_attempts'][-5:][::-1]  # Последние 5 попыток
            }
            return stats
    return None


def migrate_question_history():
    """Мигрирует старую структуру истории вопросов к новой"""
    history = load_question_history()

    # Если история в старом формате (dict с ключами часов), конвертируем в новый формат
    if 'sessions' not in history:
        old_history = history
        history = {'sessions': [], 'current_session': 0}

        for hour_key, questions in old_history.items():
            if hour_key.startswith(('202', 'session_')):
                session_data = {
                    'key': hour_key,
                    'timestamp': datetime.now().isoformat(),
                    'questions': questions
                }
                history['sessions'].append(session_data)

        save_question_history(history)
        print("Миграция истории вопросов завершена")

    return history


# Инициализация при запуске
if __name__ == '__main__':
    migrate_question_history()
    app.run(debug=True)