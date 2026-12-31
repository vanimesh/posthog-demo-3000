import asyncio
import logging
import os
import uuid
from datetime import datetime
from flask import Flask, render_template, redirect, url_for, flash, request, jsonify, make_response, session
from config import DevelopmentConfig
from models import db, User, Movie, MovieStats, BlogPost
from forms import SignupForm, LoginForm, ChangePlanForm, BlogPostForm
from flask_migrate import Migrate
from flask_login import LoginManager, current_user, login_user, logout_user, login_required
from flask_wtf.csrf import CSRFProtect
from posthog import Posthog
import requests
from dotenv import load_dotenv

load_dotenv()


# Configure logging
logging.basicConfig(level=logging.DEBUG)

app = Flask(__name__)
app.config.from_object(DevelopmentConfig)

# Initialize CSRF protection
csrf = CSRFProtect(app)

posthog = Posthog(app.config['PH_PROJECT_KEY'], host=app.config['PH_HOST'])
posthog.debug = True

db.init_app(app)
migrate = Migrate(app, db)

login = LoginManager(app)
login.login_view = 'login'

# --- LLM Chat setup (Gemini + PostHog MCP Progressive Agent) ---
# GeminiClient loads the project-root .env file. Keep this check lightweight
# so the Flask app can still start when chat is not configured.
chat_enabled = bool(os.getenv("GEMINI_API_KEY") and os.getenv("GEMINI_MODEL"))
POSTHOG_API_BASE = "https://eu.posthog.com"

POSTHOG_ORGANIZATION_ID = (
    "01a2aacb-6089-0000-09ea-604f6dea880a"
)

PH_PERSONAL_API_KEY = os.getenv("PH_PERSONAL_API_KEY")
@login.user_loader
def load_user(id):
    return db.session.get(User, int(id))

@app.route('/')
def index():

    family_movies = Movie.query.filter_by(genre='Family').all()
    action_movies = Movie.query.filter_by(genre='Action').all()

    response = make_response(render_template(
        'index.html',
        family_movies=family_movies,
        action_movies=action_movies,
        chat_enabled=chat_enabled
    ))

    response.delete_cookie('posthog_js')

    return response


@app.route('/movie/<int:movie_id>')
def movie(movie_id):
    movie = Movie.query.get_or_404(movie_id)
    return render_template('movie.html', movie=movie)

def formatted_now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


PLAN_PRICES = {
    "Premium": 9.99,
    "Max-imal": 19.99,
    "Free": 0
}


@app.route('/signup', methods=['GET', 'POST'])
def signup():
    form = SignupForm()
    preselected_plan = request.args.get('plan')

    if request.method == 'POST':
        app.logger.debug(f"Form data received: {request.form}")
        plan = request.form.get('plan')  # Get plan from form data
        app.logger.debug(f"Plan value: {plan}")
        
        if form.validate_on_submit() and plan in ['Free', 'Premium', 'Max-imal']:
            user = User(
                username=form.username.data,
                email=form.email.data,
                plan=plan,
                is_adult=not form.is_adult.data  
            )
            user.set_password(form.password.data)
            db.session.add(user)
            db.session.commit()
            app.logger.debug(f"New user created: {user.username} with plan: {user.plan}")
            posthog.capture(
                'user_signed_up',
                distinct_id=form.email.data,
                properties={
                    'plan': plan,
                    'date_time': formatted_now()
                }
            )
            # Subscription purchase event for Revenue Analytics
            try:
                months = 1
                price_dollars = PLAN_PRICES.get(plan, 0)
                posthog.capture(
                    'subscription_purchased',
                    distinct_id=form.email.data,
                    properties={
                        'plan': plan,
                        'months': months,
                        'price': int(round(price_dollars * 100)),
                        'currency': 'USD'
                    }
                )
            except Exception:
                app.logger.exception('Failed to capture subscription_purchased')
            flash('Congratulations, you are now a registered user!')
            return redirect(url_for('login'))
        else:
            if 'plan' not in request.form or not request.form['plan']:
                flash('Please select a plan.', 'error')
            app.logger.debug(f"Form validation failed. Errors: {form.errors}")
    
    return render_template('signup.html', form=form, preselected_plan=preselected_plan)


@app.route('/login', methods=['GET', 'POST'])

def login():
    if current_user.is_authenticated:
        return redirect(url_for('index'))
    
    form = LoginForm()
    
    if form.validate_on_submit():
        user = User.query.filter_by(username=form.username.data).first()
        
        if user is None or not user.check_password(form.password.data):
            flash('Invalid username or password', 'error')
            return redirect(url_for('login'))
        
        login_user(user, remember=True)
        posthog.capture(
            'user_logged_in',
            distinct_id=user.email,
            properties={
                'plan': user.plan,
                'date_time': formatted_now()
            }
        )

        flash('Welcome back!', 'success')
        
        next_page = request.args.get('next')
        return redirect(next_page or url_for('index'))
    
    return render_template('login.html', form=form)


@app.route('/logout')
def logout():
    if current_user.is_authenticated:
        posthog.capture(
            'user_logged_out',
            distinct_id=current_user.email,
            properties={
                'date_time': formatted_now()
            }
        )

    logout_user()
    flash('You have been logged out.')
    return redirect(url_for('index', reload='true'))


@app.route('/search', methods=['POST'])
def search():
    query = request.form.get('query')
    distinct_id = current_user.email if current_user.is_authenticated else request.remote_addr or 'anonymous'
    posthog.capture('search_performed', distinct_id=distinct_id, properties={'query': query})
    return redirect(url_for('search_results', query=query))

@app.route('/search_results')
def search_results():
    query = request.args.get('query')
    movies = Movie.query.filter(Movie.title.like(f'%{query}%')).all()
    return render_template('search_results.html', query=query, movies=movies)

@app.route('/profile', methods=['GET', 'POST'])
@login_required
def profile():
    form = ChangePlanForm()

    if request.method == 'POST':
        new_plan = request.form.get('plan')
        app.logger.debug(f"Plan to update: {new_plan}")
        if new_plan in ['Free', 'Premium', 'Max-imal']:
            current_user.plan = new_plan
            try:
                db.session.commit()
                app.logger.debug(f"User plan updated to: {new_plan}")
                flash('Your subscription plan has been updated!')
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return jsonify({'success': True})
            except Exception as e:
                db.session.rollback()
                app.logger.error(f"Error updating plan: {e}")
                flash('An error occurred while updating your plan. Please try again.', 'danger')
                if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                    return jsonify({'success': False})
        else:
            flash('Please select a valid plan.', 'danger')
            if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
                return jsonify({'success': False})
        
        if not request.headers.get('X-Requested-With') == 'XMLHttpRequest':
            return redirect(url_for('profile'))

    stats_week = [stat.to_dict() for stat in MovieStats.query.filter_by(user_id=current_user.id, time_frame='week').all()]
    stats_month = [stat.to_dict() for stat in MovieStats.query.filter_by(user_id=current_user.id, time_frame='month').all()]
    stats_year = [stat.to_dict() for stat in MovieStats.query.filter_by(user_id=current_user.id, time_frame='year').all()]

    return render_template('profile.html', user=current_user, form=form, stats_week=stats_week, stats_month=stats_month, stats_year=stats_year)
@app.route('/settings', methods=['GET', 'POST'])
@login_required
def settings():
    if request.method == 'POST':
        pass
    return render_template('settings.html', user=current_user)

@app.route('/plans', methods=['GET'])
def plans():
    return render_template('plans.html', user=current_user)

@app.route('/fourohfour', methods=['GET'])
def fourohfour():
    return render_template('404.html', user=current_user)

@app.route('/blog')
def blog():
    posts = BlogPost.query.order_by(BlogPost.timestamp.desc()).all()
    return render_template('blog.html', posts=posts)

@app.route('/delete_post/<int:post_id>', methods=['POST'])
@login_required
def delete_post(post_id):
    if not current_user.is_admin:
        return jsonify({'success': False, 'message': 'Unauthorized'}), 403

    post = BlogPost.query.get_or_404(post_id)
    db.session.delete(post)
    db.session.commit()
    return jsonify({'success': True})

@app.route('/create_post', methods=['GET', 'POST'])
@login_required
def create_post():
    form = BlogPostForm()
    if form.validate_on_submit():
        post = BlogPost(title=form.title.data, content=form.content.data)
        db.session.add(post)
        db.session.commit()
        flash('Blog post created successfully!', 'success')
        return redirect(url_for('blog'))
    return render_template('create_post.html', form=form)

@app.errorhandler(404)
def page_not_found(e):
    return render_template('404.html'), 404

@app.route('/toc')
def toc():
    return render_template('toc.html')

@app.route('/feature-flags')
@login_required  # Optional: restrict to logged-in users only
def feature_flags():
    return render_template('feature_flags.html')


def get_posthog_projects_for_email(email):
    if not PH_PERSONAL_API_KEY:
        raise RuntimeError("PH_PERSONAL_API_KEY is missing")

    headers = {
        "Authorization": f"Bearer {PH_PERSONAL_API_KEY}",
        "Content-Type": "application/json",
    }

    with requests.Session() as client:
        client.headers.update(headers)

        # Find the organisation membership.
        response = client.get(
            f"{POSTHOG_API_BASE}/api/organizations/"
            f"{POSTHOG_ORGANIZATION_ID}/members/",
            params={"search": email, "limit": 100},
            timeout=30,
        )
        response.raise_for_status()

        members = response.json().get("results", [])

        matching_members = [
            member for member in members
            if member.get("user", {}).get("email", "").lower()
            == email.lower()
        ]

        if not matching_members:
            return []

        if len(matching_members) != 1:
            raise RuntimeError("Ambiguous PostHog membership")

        membership_id = matching_members[0]["id"]

        # Retrieve project access.
        response = client.get(
            f"{POSTHOG_API_BASE}/api/organizations/"
            f"{POSTHOG_ORGANIZATION_ID}/members/project_access/",
            timeout=30,
        )
        response.raise_for_status()

        access_records = response.json().get("results", [])

        matching_access = next(
            (
                item for item in access_records
                if item.get("organization_membership_id")
                == membership_id
            ),
            None,
        )

        if not matching_access:
            return []

        return [
            {
                "project_id": project["team_id"],
                "project_name": project["team_name"],
                "access_level": project["access_level"],
            }
            for project in matching_access.get("projects", [])
        ]
@app.route("/api/posthog/projects", methods=["GET"])
@login_required
def posthog_projects_api():
    try:
        projects = get_posthog_projects_for_email(
            current_user.email
        )

        return jsonify({
            "success": True,
            "projects": projects,
        })

    except requests.RequestException:
        app.logger.exception("PostHog API request failed")

        return jsonify({
            "success": False,
            "error": "Unable to retrieve PostHog projects."
        }), 502

    except Exception:
        app.logger.exception("Project discovery failed")

        return jsonify({
            "success": False,
            "error": "Project discovery failed."
        }), 500
# --- Chat routes ---
@app.route('/chat', methods=['GET'])
@login_required
def chat_page():
    if not chat_enabled:
        return redirect(url_for('index'))
    return render_template('chat.html', chat_enabled=chat_enabled)


@app.route('/chat', methods=['POST'])
@login_required
@csrf.exempt
def chat_api():
    if not chat_enabled:
        return jsonify({'error': 'Chat disabled: configure GEMINI_API_KEY and GEMINI_MODEL'}), 400

    payload = request.get_json(silent=True) or {}
    user_message = (payload.get('message') or request.form.get('message') or '').strip()
    if not user_message:
        return jsonify({'error': 'Message required'}), 400

    # Establish a stable conversation id for PostHog trace correlation.
    if 'conversation_id' not in session:
        session['conversation_id'] = uuid.uuid4().hex
    conversation_id = session['conversation_id']

    distinct_id = (
        current_user.email
        if current_user.is_authenticated
        else request.remote_addr or 'anonymous'
    )

    try:
        # The Progressive Agent currently accepts one question string, rather
        # than structured chat messages. Supply a bounded recent history as
        # textual context so follow-up questions can refer to earlier turns.
        history = session.get('history', [])
        recent_history = history[-10:]
        if recent_history:
            context_lines = []
            for item in recent_history:
                role = item.get('role', 'unknown').capitalize()
                content = item.get('content', '')
                if content:
                    context_lines.append(f'{role}: {content}')
            agent_question = (
                'Use the following recent conversation as context. '
                'Answer the current user message, and use PostHog MCP tools '
                'when data retrieval is needed.\n\n'
                + '\n'.join(context_lines)
                + f'\n\nCurrent user message: {user_message}'
            )
        else:
            agent_question = user_message

        # Import lazily: missing Gemini configuration should not prevent the
        # rest of the HogFlix application from starting.
        from services.progressive_agent_service import ask_posthog_progressive

        # Flask handles this route synchronously; asyncio.run bridges to the
        # agent's async MCP/Gemini workflow for the standard WSGI request path.
        ai_text = asyncio.run(ask_posthog_progressive(agent_question))
        if not ai_text:
            ai_text = '(no response)'

        # Keep a bounded session history to avoid unbounded cookie growth.
        history.extend([
            {'role': 'user', 'content': user_message},
            {'role': 'assistant', 'content': ai_text},
        ])
        session['history'] = history[-12:]
        session.modified = True

        # Capture the generation in PostHog. The Progressive Agent performs
        # the actual Gemini and MCP calls; this event provides a UI-level trace.
        try:
            posthog.capture(
                '$ai_generation',
                distinct_id=distinct_id,
                properties={
                    '$ai_model': os.getenv('GEMINI_MODEL', 'unknown'),
                    '$ai_provider': 'google',
                    '$ai_input': user_message,
                    '$ai_output': ai_text,
                    '$ai_trace_id': conversation_id,
                    'conversation_id': conversation_id,
                    'agent': 'posthog_mcp_progressive_agent',
                }
            )
        except Exception:
            app.logger.exception('Failed to capture $ai_generation')

        return jsonify({'message': ai_text})

    except Exception:
        app.logger.exception('Gemini + PostHog MCP chat API error')
        return jsonify({'error': 'Failed to generate response. Check the Flask and Progressive Agent logs.'}), 500

if __name__ == '__main__':
    # app.run(debug=True, host=app.config['APP_HOST'], port=app.config['APP_PORT'])
    app.run(debug=True)
