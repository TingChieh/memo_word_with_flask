from datetime import date, timedelta
import math
from urllib.parse import urlparse

from flask import flash, redirect, render_template, request, url_for
from flask_login import current_user, login_required, login_user, logout_user
from sqlalchemy import func, or_
from sqlalchemy.exc import IntegrityError

from app import app, db
from app.forms import (
    AddWordForm,
    BulkDeleteForm,
    BulkEditForm,
    DeleteWordForm,
    EditWordForm,
    ImportWordsForm,
    LoginForm,
    RegistrationForm,
    ReviewForm,
    SearchForm,
)
from app.models import ReviewLog, User, Word


def _today() -> date:
    return date.today()


def _update_schedule(word: Word, success: bool) -> None:
    intervals = app.config.get('REVIEW_INTERVALS', [1, 2, 4, 7, 15, 30])
    today = _today()
    current_level = max(int(word.level or 0), 0)
    if success:
        current_level = min(current_level + 1, len(intervals) - 1)
        delta_days = intervals[current_level]
    else:
        current_level = max(current_level - 1, 0)
        delta_days = intervals[0]

    word.level = current_level
    word.last_review = today
    word.next_review = today + timedelta(days=delta_days)
    log = ReviewLog(word=word, reviewed_at=today, result='pass' if success else 'fail')
    db.session.add(log)


def _parse_markdown_table(markdown: str) -> list[tuple[str, str]]:
    entries: list[tuple[str, str]] = []
    for line in markdown.splitlines():
        if '|' not in line:
            continue
        raw_parts = [part.strip() for part in line.strip().split('|')]
        if raw_parts and raw_parts[0] == '':
            raw_parts = raw_parts[1:]
        if raw_parts and raw_parts[-1] == '':
            raw_parts = raw_parts[:-1]
        if len(raw_parts) < 2:
            continue
        word_text, meaning_text = raw_parts[0], raw_parts[1]
        if not word_text or word_text.lower() in {'words', 'word'}:
            continue
        if set(word_text) <= {'-', ' '}:
            continue
        meaning_text = meaning_text.replace('<br>', '\n').replace('<br/>', '\n').strip()
        entries.append((word_text.strip(), meaning_text.strip()))
    return entries


@app.route('/')
def landing():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    return render_template('landing.html', title='Welcome')


@app.route('/dashboard')
@app.route('/index')
@login_required
def index():
    today = _today()
    user = current_user
    base_query = Word.query.filter_by(user_id=user.id)

    total_words = base_query.count()
    due_count = base_query.filter(Word.next_review <= today).count()
    learned_count = base_query.filter(Word.level >= 4).count()

    due_words = (
        base_query.filter(Word.next_review <= today)
        .order_by(Word.next_review.asc(), Word.word.asc())
        .limit(10)
        .all()
    )
    upcoming_words = (
        base_query.filter(Word.next_review > today)
        .order_by(Word.next_review.asc(), Word.word.asc())
        .limit(10)
        .all()
    )

    stats = {
        'total': total_words,
        'due': due_count,
        'learned': learned_count,
    }

    min_year = user.created_at.year
    max_year = today.year
    available_years = list(range(min_year, max_year + 1))
    selected_year = request.args.get('year', type=int) or max_year
    if selected_year not in available_years:
        selected_year = max_year

    start_date = date(selected_year, 1, 1)
    end_of_year = date(selected_year, 12, 31)
    reference_today = today if selected_year == today.year else end_of_year

    added_counts_query = (
        db.session.query(Word.created_at, func.count(Word.id))
        .filter(
            Word.user_id == user.id,
            Word.created_at >= start_date,
            Word.created_at <= end_of_year,
        )
        .group_by(Word.created_at)
    )
    added_counts = {row[0]: row[1] for row in added_counts_query}

    review_counts_query = (
        db.session.query(ReviewLog.reviewed_at, func.count(ReviewLog.id))
        .join(Word)
        .filter(
            Word.user_id == user.id,
            ReviewLog.reviewed_at >= start_date,
            ReviewLog.reviewed_at <= end_of_year,
        )
        .group_by(ReviewLog.reviewed_at)
    )
    review_counts = {row[0]: row[1] for row in review_counts_query}

    heatmap_added = _build_heatmap_data(added_counts, start_date, end_of_year, reference_today)
    heatmap_reviewed = _build_heatmap_data(review_counts, start_date, end_of_year, reference_today)

    return render_template(
        'index.html',
        title='Dashboard',
        stats=stats,
        due_words=due_words,
        upcoming_words=upcoming_words,
        heatmap_added=heatmap_added,
        heatmap_reviewed=heatmap_reviewed,
        selected_year=selected_year,
        available_years=available_years,
    )


@app.route('/add', methods=['GET', 'POST'])
@login_required
def add_word():
    return redirect(url_for('import_words'))


@app.route('/review', methods=['GET', 'POST'])
@login_required
def review():
    today = _today()
    current_word = (
        Word.query.filter_by(user_id=current_user.id)
        .filter(Word.next_review <= today)
        .order_by(Word.next_review.asc(), Word.word.asc())
        .first()
    )

    if current_word is None:
        return render_template('review.html', title='Review', word=None, form=None, remaining=0)

    remaining = (
        Word.query.filter_by(user_id=current_user.id)
        .filter(Word.next_review <= today)
        .count()
    )
    form = ReviewForm()
    if request.method == 'GET':
        form.word_id.data = str(current_word.id)

    if form.validate_on_submit():
        try:
            target_id = int(form.word_id.data)
        except (TypeError, ValueError):
            flash('Invalid word reference. Try again.')
            return redirect(url_for('review'))

        word = Word.query.filter_by(id=target_id, user_id=current_user.id).first()
        if word is None or word.next_review is None or word.next_review > today:
            flash('Could not find that word. Please try again.')
            return redirect(url_for('review'))

        success = bool(form.remembered.data)
        _update_schedule(word, success)
        db.session.commit()
        flash('Great job!' if success else 'Scheduled an extra review to help lock it in.')
        return redirect(url_for('review'))

    return render_template(
        'review.html',
        title='Review',
        word=current_word,
        form=form,
        remaining=remaining,
    )


@app.route('/words')
@login_required
def words():
    form = SearchForm(request.args, meta={'csrf': False})
    delete_form = DeleteWordForm()
    bulk_delete_form = BulkDeleteForm()
    base_query = Word.query.filter_by(user_id=current_user.id)

    stats = {
        'total': base_query.count(),
        'due': base_query.filter(Word.next_review <= _today()).count(),
        'mastered': base_query.filter(Word.level >= 4).count(),
    }

    query = base_query
    keyword = ''
    if form.validate():
        keyword = (form.q.data or '').strip()
        if keyword:
            like_pattern = f"%{keyword}%"
            query = query.filter(or_(Word.word.ilike(like_pattern), Word.meaning.ilike(like_pattern)))
    all_words = query.order_by(Word.word.asc()).all()
    return render_template(
        'words.html',
        title='All Words',
        words=all_words,
        form=form,
        keyword=keyword,
        delete_form=delete_form,
        stats=stats,
        bulk_delete_form=bulk_delete_form,
    )


def _build_heatmap_data(counts: dict, start_date: date, end_date: date, reference_today: date):
    first_week_start = start_date - timedelta(days=start_date.weekday())
    last_week_end = end_date + timedelta(days=(6 - end_date.weekday()))

    max_count = max(counts.values(), default=0)
    total = sum(counts.values())

    weeks = []
    current = first_week_start
    while current <= last_week_end:
        week = []
        for _ in range(7):
            day_date = current
            count = counts.get(day_date, 0)
            if day_date < start_date:
                status = 'padding'
                level = 0
            elif day_date > reference_today:
                status = 'future'
                level = 0
            elif count == 0:
                status = 'empty'
                level = 0
            else:
                status = 'active'
                level = 1 if max_count == 0 else max(1, min(4, math.ceil(count / max_count * 4)))
            week.append(
                {
                    'date': day_date.isoformat(),
                    'count': count,
                    'status': status,
                    'level': level,
                }
            )
            current += timedelta(days=1)
        weeks.append(week)

    return {
        'weeks': weeks,
        'max_count': max_count,
        'total': total,
    }


@app.route('/words/<int:word_id>/edit', methods=['GET', 'POST'])
@login_required
def edit_word(word_id: int):
    word = Word.query.filter_by(id=word_id, user_id=current_user.id).first_or_404()
    form = EditWordForm(obj=word)
    delete_form = DeleteWordForm()
    if form.validate_on_submit():
        word.word = form.word.data.strip()
        word.meaning = (form.meaning.data or '').strip()
        word.example = (form.example.data or '').strip()
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash('That word already exists in your list.')
            return redirect(url_for('edit_word', word_id=word.id))
        flash('Word updated.')
        return redirect(url_for('words'))
    return render_template('edit_word.html', title='Edit Word', form=form, word=word, delete_form=delete_form)


@app.route('/words/<int:word_id>/delete', methods=['POST'])
@login_required
def delete_word(word_id: int):
    form = DeleteWordForm()
    if not form.validate_on_submit():
        flash('Invalid request.')
        return redirect(url_for('words'))
    word = Word.query.filter_by(id=word_id, user_id=current_user.id).first_or_404()
    word_label = word.word
    db.session.delete(word)
    db.session.commit()
    flash(f"Deleted '{word_label}'.")
    return redirect(url_for('words'))


@app.route('/words/bulk-delete', methods=['POST'])
@login_required
def bulk_delete_words():
    form = BulkDeleteForm()
    if not form.validate_on_submit():
        flash('Select at least one word before deleting.')
        return redirect(url_for('words'))

    ids = [int(i) for i in form.word_ids.data.split(',') if i.strip()]
    if not ids:
        flash('Select at least one word before deleting.')
        return redirect(url_for('words'))

    words = (
        Word.query.filter(Word.user_id == current_user.id, Word.id.in_(ids))
        .order_by(Word.word.asc())
        .all()
    )
    if not words:
        flash('No matching words found.')
        return redirect(url_for('words'))

    deleted_labels = [word.word for word in words]
    for word in words:
        db.session.delete(word)
    db.session.commit()
    flash(f"Deleted {len(deleted_labels)} word(s): {', '.join(deleted_labels[:5])}{'…' if len(deleted_labels) > 5 else ''}")
    return redirect(url_for('words'))


@app.route('/words/bulk-edit', methods=['GET', 'POST'])
@login_required
def bulk_edit_words():
    form = BulkEditForm()
    ids_param = request.args.get('ids') if request.method == 'GET' else form.word_ids.data
    if not ids_param:
        flash('Select at least one word to edit.')
        return redirect(url_for('words'))

    try:
        ids = [int(i) for i in ids_param.split(',') if i.strip()]
    except ValueError:
        flash('Invalid selection.')
        return redirect(url_for('words'))

    if not ids:
        flash('Select at least one word to edit.')
        return redirect(url_for('words'))

    words = (
        Word.query.filter(Word.user_id == current_user.id, Word.id.in_(ids))
        .order_by(Word.word.asc())
        .all()
    )
    if not words:
        flash('No matching words found.')
        return redirect(url_for('words'))

    if request.method == 'POST' and form.validate_on_submit():
        errors = []
        updated = 0
        for word in words:
            new_word = (request.form.get(f'word-{word.id}', '') or '').strip()
            new_meaning = (request.form.get(f'meaning-{word.id}', '') or '').strip()
            new_example = (request.form.get(f'example-{word.id}', '') or '').strip()

            if not new_word or not new_meaning:
                errors.append(f"Word '{word.word}' requires both word and meaning.")
                continue

            duplicate = (
                Word.query.filter_by(user_id=current_user.id, word=new_word)
                .filter(Word.id != word.id)
                .first()
            )
            if duplicate:
                errors.append(f"'{new_word}' already exists.")
                continue

            word.word = new_word
            word.meaning = new_meaning
            word.example = new_example
            updated += 1

        if updated:
            db.session.commit()
            flash(f'Updated {updated} word(s).')
        for message in errors:
            flash(message)
        return redirect(url_for('words'))

    form.word_ids.data = ','.join(str(w.id) for w in words)
    return render_template('bulk_edit.html', title='Bulk Edit Words', form=form, words=words)


@app.route('/flashcards', methods=['GET', 'POST'])
@login_required
def flashcards():
    today = _today()
    shuffle = request.args.get('mode') == 'shuffle'

    due_query = Word.query.filter_by(user_id=current_user.id).filter(Word.next_review <= today)
    due_count = due_query.count()

    base_query = due_query if due_count else Word.query.filter_by(user_id=current_user.id)
    if shuffle:
        random_func = func.random() if db.session.bind.dialect.name != 'mysql' else func.rand()
        current_word = base_query.order_by(random_func).first()
    else:
        current_word = base_query.order_by(Word.next_review.asc(), Word.word.asc()).first()

    upcoming = (current_word is not None) and (due_count == 0)
    remaining = due_count

    form = ReviewForm()
    if current_word and request.method == 'GET':
        form.word_id.data = str(current_word.id)

    if current_word and form.validate_on_submit():
        try:
            target_id = int(form.word_id.data)
        except (TypeError, ValueError):
            flash('Invalid word reference. Try again.')
            return redirect(url_for('flashcards'))

        word = Word.query.filter_by(id=target_id, user_id=current_user.id).first()
        if word is None:
            flash('Could not find that word. Please try again.')
            return redirect(url_for('flashcards'))

        success = bool(form.remembered.data)
        _update_schedule(word, success)
        db.session.commit()
        flash('Great job!' if success else 'Scheduled an extra review to help lock it in.')
        next_mode = 'shuffle' if shuffle else None
        return redirect(url_for('flashcards', mode=next_mode))

    return render_template(
        'flashcards.html',
        title='Flashcards',
        word=current_word,
        form=form,
        remaining=remaining,
        upcoming=upcoming,
        shuffle=shuffle,
    )


@app.route('/import', methods=['GET', 'POST'])
@login_required
def import_words():
    bulk_form = ImportWordsForm(prefix='bulk')
    single_form = AddWordForm(prefix='single')

    if single_form.submit.data and single_form.validate_on_submit():
        word_text = single_form.word.data.strip()
        meaning = (single_form.meaning.data or '').strip()
        example = (single_form.example.data or '').strip()
        today = _today()

        existing = Word.query.filter_by(user_id=current_user.id, word=word_text).first()
        if existing:
            flash('That word already exists in your list.')
            return redirect(url_for('import_words'))

        new_word = Word(
            user_id=current_user.id,
            word=word_text,
            meaning=meaning,
            example=example,
            level=0,
            created_at=today,
            next_review=today,
        )
        db.session.add(new_word)
        db.session.commit()
        flash(f"Added '{new_word.word}'.")
        return redirect(url_for('import_words'))

    if bulk_form.submit.data and bulk_form.validate_on_submit():
        content_parts = []
        if bulk_form.markdown_file.data:
            uploaded = bulk_form.markdown_file.data.read()
            try:
                content_parts.append(uploaded.decode('utf-8'))
            except UnicodeDecodeError:
                flash('Could not read file. Please ensure it is UTF-8 encoded.')
                return redirect(url_for('import_words'))
        if bulk_form.markdown_text.data:
            content_parts.append(bulk_form.markdown_text.data)

        combined = '\n'.join(content_parts).strip()
        if not combined:
            flash('Please upload a Markdown file or paste table content.')
            return redirect(url_for('import_words'))

        parsed_entries = _parse_markdown_table(combined)
        if not parsed_entries:
            flash('No words found in the provided content.')
            return redirect(url_for('import_words'))

        existing_words = {
            w.word.lower(): w
            for w in Word.query.filter_by(user_id=current_user.id).all()
        }

        added = 0
        skipped = 0
        today = _today()
        for word_text, meaning_text in parsed_entries:
            key = word_text.lower()
            if key in existing_words:
                skipped += 1
                continue
            new_word = Word(
                user_id=current_user.id,
                word=word_text,
                meaning=meaning_text,
                example='',
                level=0,
                created_at=today,
                next_review=today,
            )
            db.session.add(new_word)
            existing_words[key] = new_word
            added += 1

        if added:
            db.session.commit()

        flash(f'Imported {added} new word(s). {skipped} duplicate(s) skipped.')
        return redirect(url_for('words'))

    return render_template('import.html', title='Import Words', bulk_form=bulk_form, single_form=single_form)


@app.route('/login', methods=['GET', 'POST'])
def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = LoginForm()
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        if user is None or not user.check_password(form.password.data):
            flash('Invalid username or password.')
            return redirect(url_for('login'))
        login_user(user, remember=form.remember_me.data)
        next_page = request.args.get('next')
        if not next_page or urlparse(next_page).netloc != '':
            next_page = url_for('index')
        return redirect(next_page)
    return render_template('login.html', title='Sign In', form=form)


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('landing'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(username=form.username.data.strip(), email=(form.email.data or '').strip() or None)
        user.set_password(form.password.data)
        db.session.add(user)
        try:
            db.session.commit()
        except IntegrityError:
            db.session.rollback()
            flash('Unable to create account. Please try a different username or email.')
            return redirect(url_for('register'))
        flash('Account created. Please sign in.')
        return redirect(url_for('login'))
    return render_template('register.html', title='Create Account', form=form)
