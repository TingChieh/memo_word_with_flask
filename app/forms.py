import re

from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import BooleanField, HiddenField, PasswordField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, EqualTo, Length, Optional, ValidationError

from app.models import User


class WordForm(FlaskForm):
    word = StringField('Word', validators=[DataRequired(), Length(max=128)])
    meaning = TextAreaField('Meaning', validators=[DataRequired()])
    example = TextAreaField('Example Sentence')


class AddWordForm(WordForm):
    submit = SubmitField('Add Word')


class ReviewForm(FlaskForm):
    word_id = HiddenField(validators=[DataRequired()])
    remembered = SubmitField('I remembered it')
    forgot = SubmitField('Needs more practice')


class EditWordForm(WordForm):
    submit = SubmitField('Save changes')


class DeleteWordForm(FlaskForm):
    submit = SubmitField('Delete')


class LoginForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired()])
    password = PasswordField('Password', validators=[DataRequired()])
    remember_me = BooleanField('Remember me')
    submit = SubmitField('Sign in')


class RegistrationForm(FlaskForm):
    username = StringField('Username', validators=[DataRequired(), Length(min=3, max=64)])
    email = StringField('Email', validators=[Optional(), Length(max=120)])
    password = PasswordField('Password', validators=[DataRequired(), Length(min=6)])
    password2 = PasswordField('Repeat Password', validators=[DataRequired(), EqualTo('password')])
    submit = SubmitField('Create account')

    def validate_username(self, field):
        if User.query.filter_by(username=field.data).first():
            raise ValidationError('This username is already taken.')

    def validate_email(self, field):
        if not field.data:
            return
        if not re.match(r"^[^@\s]+@[^@\s]+\.[^@\s]+$", field.data):
            raise ValidationError('Please enter a valid email address.')
        if User.query.filter_by(email=field.data).first():
            raise ValidationError('This email is already registered.')


class ImportWordsForm(FlaskForm):
    markdown_file = FileField('Upload Markdown file', validators=[FileAllowed(['md'], 'Markdown files only.')])
    markdown_text = TextAreaField('Or paste table content here')
    submit = SubmitField('Import words')


class SearchForm(FlaskForm):
    q = StringField('Keyword', validators=[Optional(), Length(max=128)])
    submit = SubmitField('Search')


class BulkDeleteForm(FlaskForm):
    word_ids = HiddenField(validators=[DataRequired()])
    submit = SubmitField('Delete selected')


class BulkEditForm(FlaskForm):
    word_ids = HiddenField(validators=[DataRequired()])
    submit = SubmitField('Save changes')
