"""add github project tracing

Revision ID: f6a7b8c9d0e1
Revises: e5f6a7b8c9d0
Create Date: 2026-07-24 00:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


revision = 'f6a7b8c9d0e1'
down_revision = 'e5f6a7b8c9d0'
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        'project_repository',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('project_id', sa.Integer(), nullable=False),
        sa.Column('provider', sa.String(length=20), nullable=False),
        sa.Column('github_owner', sa.String(length=120), nullable=False),
        sa.Column('github_repo', sa.String(length=120), nullable=False),
        sa.Column('repo_url', sa.String(length=500), nullable=False),
        sa.Column('default_branch', sa.String(length=120), nullable=True),
        sa.Column('installation_id', sa.String(length=80), nullable=True),
        sa.Column('sync_status', sa.String(length=20), nullable=False),
        sa.Column('sync_error', sa.Text(), nullable=True),
        sa.Column('last_synced_at', sa.DateTime(), nullable=True),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['user.id']),
        sa.ForeignKeyConstraint(['project_id'], ['project.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('project_id'),
    )
    op.create_index(op.f('ix_project_repository_github_owner'), 'project_repository',
                    ['github_owner'], unique=False)
    op.create_index(op.f('ix_project_repository_github_repo'), 'project_repository',
                    ['github_repo'], unique=False)
    op.create_index(op.f('ix_project_repository_installation_id'), 'project_repository',
                    ['installation_id'], unique=False)
    op.create_index(op.f('ix_project_repository_last_synced_at'), 'project_repository',
                    ['last_synced_at'], unique=False)
    op.create_index(op.f('ix_project_repository_project_id'), 'project_repository',
                    ['project_id'], unique=True)
    op.create_index(op.f('ix_project_repository_sync_status'), 'project_repository',
                    ['sync_status'], unique=False)

    op.create_table(
        'git_commit',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('repository_id', sa.Integer(), nullable=False),
        sa.Column('sha', sa.String(length=40), nullable=False),
        sa.Column('branch', sa.String(length=120), nullable=True),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('author_name', sa.String(length=200), nullable=True),
        sa.Column('author_email', sa.String(length=255), nullable=True),
        sa.Column('author_login', sa.String(length=120), nullable=True),
        sa.Column('committed_at', sa.DateTime(), nullable=True),
        sa.Column('parent_shas', sa.Text(), nullable=True),
        sa.Column('html_url', sa.String(length=500), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['project_repository.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('repository_id', 'sha', 'branch',
                            name='uq_git_commit_repo_sha_branch'),
    )
    op.create_index(op.f('ix_git_commit_author_email'), 'git_commit',
                    ['author_email'], unique=False)
    op.create_index(op.f('ix_git_commit_author_login'), 'git_commit',
                    ['author_login'], unique=False)
    op.create_index(op.f('ix_git_commit_branch'), 'git_commit', ['branch'], unique=False)
    op.create_index(op.f('ix_git_commit_committed_at'), 'git_commit',
                    ['committed_at'], unique=False)
    op.create_index(op.f('ix_git_commit_repository_id'), 'git_commit',
                    ['repository_id'], unique=False)
    op.create_index(op.f('ix_git_commit_sha'), 'git_commit', ['sha'], unique=False)

    op.create_table(
        'git_pull_request',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('repository_id', sa.Integer(), nullable=False),
        sa.Column('number', sa.Integer(), nullable=False),
        sa.Column('title', sa.String(length=300), nullable=False),
        sa.Column('state', sa.String(length=30), nullable=False),
        sa.Column('author_login', sa.String(length=120), nullable=True),
        sa.Column('head_branch', sa.String(length=120), nullable=True),
        sa.Column('base_branch', sa.String(length=120), nullable=True),
        sa.Column('html_url', sa.String(length=500), nullable=True),
        sa.Column('opened_at', sa.DateTime(), nullable=True),
        sa.Column('merged_at', sa.DateTime(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['project_repository.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('repository_id', 'number', name='uq_git_pr_repo_number'),
    )
    op.create_index(op.f('ix_git_pull_request_author_login'), 'git_pull_request',
                    ['author_login'], unique=False)
    op.create_index(op.f('ix_git_pull_request_merged_at'), 'git_pull_request',
                    ['merged_at'], unique=False)
    op.create_index(op.f('ix_git_pull_request_opened_at'), 'git_pull_request',
                    ['opened_at'], unique=False)
    op.create_index(op.f('ix_git_pull_request_repository_id'), 'git_pull_request',
                    ['repository_id'], unique=False)
    op.create_index(op.f('ix_git_pull_request_state'), 'git_pull_request',
                    ['state'], unique=False)
    op.create_index(op.f('ix_git_pull_request_updated_at'), 'git_pull_request',
                    ['updated_at'], unique=False)

    op.create_table(
        'git_contributor_map',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('repository_id', sa.Integer(), nullable=False),
        sa.Column('github_login', sa.String(length=120), nullable=True),
        sa.Column('github_email', sa.String(length=255), nullable=True),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('created_by', sa.Integer(), nullable=False),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['created_by'], ['user.id']),
        sa.ForeignKeyConstraint(['repository_id'], ['project_repository.id']),
        sa.ForeignKeyConstraint(['user_id'], ['user.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('repository_id', 'github_email',
                            name='uq_git_map_repo_email'),
        sa.UniqueConstraint('repository_id', 'github_login',
                            name='uq_git_map_repo_login'),
    )
    op.create_index(op.f('ix_git_contributor_map_github_email'), 'git_contributor_map',
                    ['github_email'], unique=False)
    op.create_index(op.f('ix_git_contributor_map_github_login'), 'git_contributor_map',
                    ['github_login'], unique=False)
    op.create_index(op.f('ix_git_contributor_map_repository_id'), 'git_contributor_map',
                    ['repository_id'], unique=False)
    op.create_index(op.f('ix_git_contributor_map_user_id'), 'git_contributor_map',
                    ['user_id'], unique=False)

    op.create_table(
        'git_sync_event',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('repository_id', sa.Integer(), nullable=False),
        sa.Column('event_type', sa.String(length=80), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=False),
        sa.Column('message', sa.Text(), nullable=True),
        sa.Column('created_at', sa.DateTime(), nullable=True),
        sa.ForeignKeyConstraint(['repository_id'], ['project_repository.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(op.f('ix_git_sync_event_created_at'), 'git_sync_event',
                    ['created_at'], unique=False)
    op.create_index(op.f('ix_git_sync_event_event_type'), 'git_sync_event',
                    ['event_type'], unique=False)
    op.create_index(op.f('ix_git_sync_event_repository_id'), 'git_sync_event',
                    ['repository_id'], unique=False)
    op.create_index(op.f('ix_git_sync_event_status'), 'git_sync_event',
                    ['status'], unique=False)


def downgrade():
    op.drop_index(op.f('ix_git_sync_event_status'), table_name='git_sync_event')
    op.drop_index(op.f('ix_git_sync_event_repository_id'), table_name='git_sync_event')
    op.drop_index(op.f('ix_git_sync_event_event_type'), table_name='git_sync_event')
    op.drop_index(op.f('ix_git_sync_event_created_at'), table_name='git_sync_event')
    op.drop_table('git_sync_event')

    op.drop_index(op.f('ix_git_contributor_map_user_id'), table_name='git_contributor_map')
    op.drop_index(op.f('ix_git_contributor_map_repository_id'),
                  table_name='git_contributor_map')
    op.drop_index(op.f('ix_git_contributor_map_github_login'),
                  table_name='git_contributor_map')
    op.drop_index(op.f('ix_git_contributor_map_github_email'),
                  table_name='git_contributor_map')
    op.drop_table('git_contributor_map')

    op.drop_index(op.f('ix_git_pull_request_updated_at'), table_name='git_pull_request')
    op.drop_index(op.f('ix_git_pull_request_state'), table_name='git_pull_request')
    op.drop_index(op.f('ix_git_pull_request_repository_id'),
                  table_name='git_pull_request')
    op.drop_index(op.f('ix_git_pull_request_opened_at'), table_name='git_pull_request')
    op.drop_index(op.f('ix_git_pull_request_merged_at'), table_name='git_pull_request')
    op.drop_index(op.f('ix_git_pull_request_author_login'),
                  table_name='git_pull_request')
    op.drop_table('git_pull_request')

    op.drop_index(op.f('ix_git_commit_sha'), table_name='git_commit')
    op.drop_index(op.f('ix_git_commit_repository_id'), table_name='git_commit')
    op.drop_index(op.f('ix_git_commit_committed_at'), table_name='git_commit')
    op.drop_index(op.f('ix_git_commit_branch'), table_name='git_commit')
    op.drop_index(op.f('ix_git_commit_author_login'), table_name='git_commit')
    op.drop_index(op.f('ix_git_commit_author_email'), table_name='git_commit')
    op.drop_table('git_commit')

    op.drop_index(op.f('ix_project_repository_sync_status'),
                  table_name='project_repository')
    op.drop_index(op.f('ix_project_repository_project_id'),
                  table_name='project_repository')
    op.drop_index(op.f('ix_project_repository_last_synced_at'),
                  table_name='project_repository')
    op.drop_index(op.f('ix_project_repository_installation_id'),
                  table_name='project_repository')
    op.drop_index(op.f('ix_project_repository_github_repo'),
                  table_name='project_repository')
    op.drop_index(op.f('ix_project_repository_github_owner'),
                  table_name='project_repository')
    op.drop_table('project_repository')
