pipeline {
    agent any

    options {
        timeout(time: 30, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '20', artifactNumToKeepStr: '10'))
        disableConcurrentBuilds()
        ansiColor('xterm')
    }

    parameters {
        booleanParam(
            name: 'RUN_MIGRATIONS',
            defaultValue: true,
            description: 'Run Alembic migrations against Oracle database'
        )
        booleanParam(
            name: 'DEPLOY_APP',
            defaultValue: true,
            description: 'Deploy frontend build and restart systemd backend service'
        )
        booleanParam(
            name: 'IMPORT_LEGACY_CORPUS',
            defaultValue: false,
            description: 'Synchronize data/processed/ JSON corpus into the database'
        )
    }

    environment {
        VENV = "${WORKSPACE}/.venv-jenkins"
        PATH = "${WORKSPACE}/.venv-jenkins/bin:${env.PATH}"
        OFFER_APP_ENVIRONMENT = 'production'
        OFFER_APP_REQUIRE_THREE_CHARACTER_TABLES = 'true'
        OFFER_APP_DATABASE_NAME_MAP = 'database/oracle_name_map.json'
        
        // In production Jenkins, bind these via Jenkins Credentials Store:
        // OFFER_APP_DATABASE_URL = credentials('smartoffre-oracle-db-url')
        // OFFER_APP_JWT_SECRET_KEY = credentials('smartoffre-jwt-secret')
    }

    stages {
        stage('1. Pre-flight & Tool Check') {
            steps {
                sh '''
                echo "=== System & Dependency Check ==="
                python3 --version || exit 1
                node --version || exit 1
                npm --version || exit 1
                
                # Check for LibreOffice (required for DOCX-to-PDF pipeline)
                if command -v soffice >/dev/null 2>&1; then
                    soffice --version
                else
                    echo "[WARNING] soffice (LibreOffice) not found in PATH."
                fi
                
                # Prepare reports directory for Jenkins Test Result Publisher
                mkdir -p reports
                '''
            }
        }

        stage('2. Python Environment & Dependencies') {
            steps {
                sh '''
                if [ ! -d "${VENV}" ]; then
                    python3 -m venv ${VENV}
                fi
                ${VENV}/bin/pip install --upgrade pip setuptools wheel
                ${VENV}/bin/pip install -e ".[dev,oracle]"
                '''
            }
        }

        stage('3. Oracle 3-Letter Schema Verification') {
            steps {
                sh '''
                echo "=== Validating Oracle Physical Name Mapping ==="
                MAP_FILE="${OFFER_APP_DATABASE_NAME_MAP}"
                if [ ! -f "$MAP_FILE" ]; then
                    if [ -f "database/oracle_name_map.example.json" ]; then
                        echo "[INFO] Copying oracle_name_map.example.json to $MAP_FILE"
                        cp database/oracle_name_map.example.json "$MAP_FILE"
                    else
                        echo "[ERROR] Oracle name map file missing: $MAP_FILE"
                        exit 1
                    fi
                fi

                # Validate all 19 tables map to valid 3-letter Oracle identifiers
                ${VENV}/bin/python -m offer_api.scripts.validate_name_map \
                    --require-three-character-tables "$MAP_FILE"

                # Generate DDL for audit / record keeping
                ${VENV}/bin/python -m offer_api.scripts.compile_oracle_ddl \
                    --require-three-character-tables "$MAP_FILE" \
                    --output reports/oracle_compiled_schema.sql
                '''
            }
        }

        stage('4. Backend Test Suite') {
            steps {
                sh '''
                echo "=== Running Pytest Unit & Integration Tests ==="
                ${VENV}/bin/python -m pytest --junitxml=reports/pytest-report.xml -v
                '''
            }
        }

        stage('5. Frontend Quality & Build') {
            steps {
                dir('frontend') {
                    sh '''
                    echo "=== Frontend Dependency Installation & Typecheck ==="
                    npm ci || npm install
                    npm run typecheck

                    echo "=== Running Frontend Vitest Suite ==="
                    npm run test

                    echo "=== Compiling Production Assets ==="
                    npm run build
                    test -f dist/index.html || { echo "[ERROR] Build failed: dist/index.html missing"; exit 1; }
                    '''
                }
            }
        }

        stage('6. Database Migration (Oracle)') {
            when {
                expression { return params.RUN_MIGRATIONS && env.OFFER_APP_DATABASE_URL }
            }
            steps {
                sh '''
                echo "=== Running Alembic Database Migrations ==="
                ${VENV}/bin/python -m alembic -c backend/alembic.ini upgrade head

                if [ "${params.IMPORT_LEGACY_CORPUS}" = "true" ]; then
                    echo "=== Synchronizing Legacy Reference Corpus ==="
                    ${VENV}/bin/python scripts/import_legacy_corpus.py
                fi
                '''
            }
        }

        stage('7. Deployment & Service Reload') {
            when {
                expression { return params.DEPLOY_APP }
            }
            steps {
                sh '''
                echo "=== Deploying Static Web Assets ==="
                TARGET_WEB_DIR="/var/www/smartoffre"
                if [ -d "$TARGET_WEB_DIR" ]; then
                    sudo rsync -av --delete frontend/dist/ "$TARGET_WEB_DIR/"
                else
                    echo "[NOTICE] Target web dir $TARGET_WEB_DIR does not exist. Skipping web asset sync."
                fi

                echo "=== Reloading SmartOffre Backend Service ==="
                if systemctl is-active --quiet smartoffre-api; then
                    sudo systemctl reload-or-restart smartoffre-api
                elif [ -f /etc/systemd/system/smartoffre-api.service ]; then
                    sudo systemctl restart smartoffre-api
                else
                    echo "[NOTICE] Service smartoffre-api not configured on this host."
                fi
                '''
            }
        }

        stage('8. Post-Deploy Smoke Health Check') {
            when {
                expression { return params.DEPLOY_APP }
            }
            steps {
                sh '''
                echo "=== Validating API Health ==="
                API_URL="http://127.0.0.1:8000/api/v1/health"
                for i in $(seq 1 10); do
                    if curl -sSf "$API_URL" > /dev/null 2>&1; then
                        echo "API is healthy and responding at $API_URL"
                        curl -s "$API_URL"
                        exit 0
                    fi
                    echo "Waiting for API service to become ready... (attempt $i/10)"
                    sleep 2
                done
                echo "[WARNING] Health check endpoint did not respond within 20 seconds."
                '''
            }
        }
    }

    post {
        always {
            // Publish test results to Jenkins UI
            junit testResults: 'reports/*.xml', allowEmptyResults: true
            
            // Archive compiled Oracle schema and build artifacts
            archiveArtifacts artifacts: 'reports/oracle_compiled_schema.sql', allowEmptyArchive: true
        }
        success {
            echo "Pipeline completed successfully for commit ${env.GIT_COMMIT}."
        }
        failure {
            echo "[ALERT] Pipeline failed on stage ${env.STAGE_NAME}. Please review test and build logs."
        }
    }
}
