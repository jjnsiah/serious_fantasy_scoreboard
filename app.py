from flask import Flask, render_template, request, redirect, url_for
from flask_sqlalchemy import SQLAlchemy
import os

# Initialize Flask app for Fantasy Scoreboard
app = Flask(__name__)
db_uri = os.environ.get('DATABASE_URL', 'sqlite:///fantasy.db')
if db_uri.startswith('postgres://'):
    db_uri = db_uri.replace('postgres://', 'postgresql://')  # Fix for SQLAlchemy
app.config['SQLALCHEMY_DATABASE_URI'] = db_uri
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
db = SQLAlchemy(app)

# Database models for Fantasy Scoreboard
class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)

class Competition(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), nullable=False)
    year = db.Column(db.Integer, nullable=False)
    __table_args__ = (db.UniqueConstraint('name', 'year', name='unique_comp_year'),)

class Result(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    comp_id = db.Column(db.Integer, db.ForeignKey('competition.id'), nullable=False)
    points = db.Column(db.Integer, nullable=False, default=0)

# Create database tables if they don't exist
with app.app_context():
    db.create_all()

# Home page: Show points table and charts for Fantasy Scoreboard
@app.route('/', methods=['GET', 'POST'])
def index():
    # Fetch all unique competition names
    all_comp_names = db.session.query(Competition.name).distinct().order_by(Competition.name).all()
    all_comp_names = [n[0] for n in all_comp_names]

    # Get selected competition names from form (or all if none selected)
    selected_comp_names = request.form.getlist('comp_names') if request.method == 'POST' else all_comp_names
    if not selected_comp_names:
        selected_comp_names = all_comp_names

    # Get competition IDs for selected competition names
    selected_comp_ids = db.session.query(Competition.id).filter(Competition.name.in_(selected_comp_names)).all()
    selected_comp_ids = [id[0] for id in selected_comp_ids]

    # Filter queries based on selected comp_ids
    filter_condition = Result.comp_id.in_(selected_comp_ids) if selected_comp_ids else True

    # Total points
    totals_query = db.session.query(User.name, db.func.sum(Result.points).label('total_points')) \
        .join(Result, User.id == Result.user_id) \
        .filter(filter_condition) \
        .group_by(User.id) \
        .order_by(db.desc('total_points')) \
        .all()
    total_names = [name for name, _ in totals_query]
    total_points = [total for _, total in totals_query]

    # Trophies (number of 7-point wins per user)
    trophies_query = db.session.query(User.name, db.func.count(Result.id).label('trophies')) \
        .join(Result, User.id == Result.user_id) \
        .filter(Result.points == 7, filter_condition) \
        .group_by(User.id) \
        .order_by(db.desc('trophies')) \
        .all()
    trophy_names = [name for name, _ in trophies_query]
    trophy_counts = [count for _, count in trophies_query]

    # Top managers per competition type (filtered)
    top_managers = []
    comp_names_to_iterate = selected_comp_names
    for cn in comp_names_to_iterate:
        filtered_comp_ids = db.session.query(Competition.id).filter(Competition.name == cn).all()
        filtered_comp_ids = [id[0] for id in filtered_comp_ids]
        if not filtered_comp_ids:
            continue
        subquery = db.session.query(Result.user_id, db.func.sum(Result.points).label('total')) \
            .filter(Result.comp_id.in_(filtered_comp_ids)) \
            .group_by(Result.user_id) \
            .subquery()
        top = db.session.query(User.name, subquery.c.total) \
            .join(subquery, User.id == subquery.c.user_id) \
            .order_by(db.desc(subquery.c.total)) \
            .first()
        if top:
            top_managers.append({'competition': cn, 'player': top[0], 'points': top[1]})

    return render_template(
        'index.html',
        totals=totals_query,
        trophies=trophies_query,
        top_managers=top_managers,
        total_names=total_names,
        total_points=total_points,
        trophy_names=trophy_names,
        trophy_counts=trophy_counts,
        all_comp_names=all_comp_names,
        selected_comp_names=selected_comp_names
    )


# Add/edit user
@app.route('/add_user', methods=['GET', 'POST'])
def add_user():
    users = User.query.all()
    if request.method == 'POST':
        name = request.form['name']
        if name:
            existing = User.query.filter_by(name=name).first()
            if not existing:
                new_user = User(name=name)
                db.session.add(new_user)
                db.session.commit()
        return redirect(url_for('add_user'))
    return render_template('add_user.html', users=users)


# Edit user
@app.route('/edit_user/<int:user_id>', methods=['GET', 'POST'])
def edit_user(user_id):
    user = User.query.get_or_404(user_id)
    if request.method == 'POST':
        new_name = request.form['name']
        if new_name and new_name != user.name:
            existing = User.query.filter_by(name=new_name).first()
            if not existing:
                user.name = new_name
                db.session.commit()
        return redirect(url_for('add_user'))
    return render_template('edit_user.html', user=user)


# Delete user
@app.route('/delete_user/<int:user_id>', methods=['POST'])
def delete_user(user_id):
    user = User.query.get_or_404(user_id)
    # Check if user has results
    if Result.query.filter_by(user_id=user_id).count() == 0:
        db.session.delete(user)
        db.session.commit()
    return redirect(url_for('add_user'))


# Add/edit result
@app.route('/add_result', methods=['GET', 'POST'])
def add_result():
    users = User.query.all()
    # Fetch competitions with their results and user names
    comps = db.session.query(Competition,
                             db.func.group_concat(User.name + ': ' + db.cast(Result.points, db.String)).label(
                                 'participants')) \
        .outerjoin(Result, Competition.id == Result.comp_id) \
        .outerjoin(User, Result.user_id == User.id) \
        .group_by(Competition.id) \
        .all()
    # Fetch unique competition names for dropdown
    comp_names = db.session.query(Competition.name).distinct().all()
    comp_names = [name[0] for name in comp_names]

    if request.method == 'POST':
        user_id = int(request.form['user_id'])
        points = int(request.form['points'])
        year = int(request.form['year'])
        comp_name = request.form['comp_name']

        if comp_name == 'new':
            comp_name = request.form['new_comp_name']

        # Get or create competition
        comp = Competition.query.filter_by(name=comp_name, year=year).first()
        if not comp:
            comp = Competition(name=comp_name, year=year)
            db.session.add(comp)
            db.session.commit()

        # Add or update result
        existing_result = Result.query.filter_by(user_id=user_id, comp_id=comp.id).first()
        if existing_result:
            existing_result.points = points
        else:
            new_result = Result(user_id=user_id, comp_id=comp.id, points=points)
            db.session.add(new_result)
        db.session.commit()

        return redirect(url_for('add_result'))

    return render_template('add_result.html', users=users, comps=comps, comp_names=comp_names)


# Edit competition
@app.route('/edit_comp/<int:comp_id>', methods=['GET', 'POST'])
def edit_comp(comp_id):
    comp = Competition.query.get_or_404(comp_id)
    users = User.query.all()
    results = db.session.query(Result, User.name) \
        .join(User, Result.user_id == User.id) \
        .filter(Result.comp_id == comp_id) \
        .all()

    if request.method == 'POST':
        # Handle competition update
        if 'name' in request.form and 'year' in request.form:
            new_name = request.form['name']
            new_year = int(request.form['year'])
            if new_name and new_year and (new_name != comp.name or new_year != comp.year):
                existing = Competition.query.filter_by(name=new_name, year=new_year).first()
                if not existing:
                    comp.name = new_name
                    comp.year = new_year
                    db.session.commit()
        # Handle new result
        elif 'user_id' in request.form and 'points' in request.form:
            user_id = int(request.form['user_id'])
            points = int(request.form['points'])
            existing_result = Result.query.filter_by(user_id=user_id, comp_id=comp_id).first()
            if not existing_result:
                new_result = Result(user_id=user_id, comp_id=comp_id, points=points)
                db.session.add(new_result)
                db.session.commit()

        return redirect(url_for('edit_comp', comp_id=comp_id))

    return render_template('edit_comp.html', comp=comp, users=users, results=results)


# Edit result
@app.route('/edit_result/<int:result_id>', methods=['GET', 'POST'])
def edit_result(result_id):
    result = Result.query.get_or_404(result_id)
    user = User.query.get(result.user_id)
    comp = Competition.query.get(result.comp_id)

    if request.method == 'POST':
        points = int(request.form['points'])
        result.points = points
        db.session.commit()
        return redirect(url_for('edit_comp', comp_id=result.comp_id))

    return render_template('edit_result.html', result=result, user=user, comp=comp)


# Delete result
@app.route('/delete_result/<int:result_id>', methods=['POST'])
def delete_result(result_id):
    result = Result.query.get_or_404(result_id)
    comp_id = result.comp_id
    db.session.delete(result)
    db.session.commit()
    return redirect(url_for('edit_comp', comp_id=comp_id))


# Delete competition
@app.route('/delete_comp/<int:comp_id>', methods=['POST'])
def delete_comp(comp_id):
    comp = Competition.query.get_or_404(comp_id)
    # Check if competition has results
    if Result.query.filter_by(comp_id=comp_id).count() == 0:
        db.session.delete(comp)
        db.session.commit()
    return redirect(url_for('add_result'))


if __name__ == '__main__':
    app.run()