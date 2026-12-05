// Minotaur Maze app pipeline (SRS §6.2), Phase 2.
//
//   push to main -> checkout
//     -> gitleaks | tests + lint for mazecore, game, minotaur, simbots | frontend checks
//     -> build game, minotaur, frontend (and the simbots runner) images tagged <build>
//     -> integration test: four bots play complete games against the built images
//     -> push to Docker Hub -> Ansible deploy -> rollout -> Ingress smoke test
//     -> record the deployment (app_deployed events)
//
// Any failure before "Push" means nothing reaches Docker Hub or the cluster.
// Images are tagged with the Jenkins build number only, never `latest`, so
// every deploy changes the pod template and Kubernetes rolls out.
//
// Later phases add: the fun check, Trivy (report only) and notifications
// (SRS §6.2 steps 7, 9, 13).

pipeline {
    agent any

    triggers {
        // GitHub webhook via the ngrok tunnel (FR-D-03).
        githubPush()
    }

    options {
        skipDefaultCheckout()          // checked out in the Checkout stage instead
        disableConcurrentBuilds()      // one deploy at a time
        timestamps()
        timeout(time: 25, unit: 'MINUTES')
        buildDiscarder(logRotator(numToKeepStr: '30'))
    }

    environment {
        // Docker Hub account and the Jenkins credential (username + access token)
        // used to push to it. Both are the ones calculator-pipeline already uses.
        DOCKERHUB_NAMESPACE      = 'suryans77'
        DOCKERHUB_CREDENTIALS_ID = 'dockerhub-creds'

        TAG            = "${env.BUILD_NUMBER}"
        GAME_IMAGE     = "${DOCKERHUB_NAMESPACE}/game:${TAG}"
        MINOTAUR_IMAGE = "${DOCKERHUB_NAMESPACE}/minotaur:${TAG}"
        FRONTEND_IMAGE = "${DOCKERHUB_NAMESPACE}/frontend:${TAG}"
        // Built for the integration test only; never pushed or deployed.
        SIMBOTS_IMAGE  = "${DOCKERHUB_NAMESPACE}/simbots:${TAG}"

        // The Ingress, reached through the minotaur-ingress-forward systemd unit.
        APP_URL = 'http://localhost:8081/'
        // Logstash HTTP input for pipeline events (docker-compose.elk.yml, SRS §8.1).
        LOGSTASH_HTTP_URL = 'http://127.0.0.1:8095/'

        // docker-compose.yml, run as a throwaway project per build.
        CI_PROJECT = "minotaur-ci-${env.BUILD_NUMBER}"

        GITLEAKS_IMAGE    = 'ghcr.io/gitleaks/gitleaks:v8.28.0'
        BUILDKIT_PROGRESS = 'plain'
        ANSIBLE_NOCOLOR   = '1'
    }

    stages {
        stage('Checkout') {
            steps {
                script {
                    def scmVars = checkout scm
                    env.GIT_COMMIT = scmVars.GIT_COMMIT
                }
                echo "Build ${env.TAG} of commit ${env.GIT_COMMIT}"
            }
        }

        // gitleaks and the test suites are independent; run them together and
        // stop all of them as soon as one fails.
        stage('Verify') {
            failFast true
            parallel {
                stage('Secret scan') {
                    steps {
                        // Whole git history, read-only. safe.directory is needed
                        // because the container user does not own the checkout.
                        // Findings are printed redacted; any finding fails the build.
                        sh '''
                            docker run --rm \
                              -v "$WORKSPACE:/repo:ro" \
                              -e GIT_CONFIG_COUNT=1 \
                              -e GIT_CONFIG_KEY_0=safe.directory \
                              -e GIT_CONFIG_VALUE_0=/repo \
                              "$GITLEAKS_IMAGE" git /repo \
                              --redact --verbose --no-banner --no-color --exit-code 1
                        '''
                    }
                }
                // Each Dockerfile's `test` stage runs pytest and ruff against the
                // same dependencies the image ships with. type=cacheonly keeps
                // the result in the build cache without leaving an image behind.
                // The mazecore suite includes level validation (FR-G-02, FR-G-20).
                stage('Test mazecore') {
                    steps {
                        sh 'docker build --output type=cacheonly -f mazecore/Dockerfile --target test .'
                    }
                }
                stage('Test game') {
                    steps {
                        sh 'docker build --output type=cacheonly -f game/Dockerfile --target test .'
                    }
                }
                stage('Test minotaur') {
                    steps {
                        sh 'docker build --output type=cacheonly -f minotaur/Dockerfile --target test .'
                    }
                }
                stage('Test simbots') {
                    steps {
                        sh 'docker build --output type=cacheonly -f simbots/Dockerfile --target test .'
                    }
                }
                // JS syntax, the input unit tests, and nginx -t on the config.
                stage('Check frontend') {
                    steps {
                        sh 'docker build --output type=cacheonly -f frontend/Dockerfile --target test .'
                    }
                }
            }
        }

        stage('Build images') {
            // Reuses the dependency layers cached by the test builds; the build
            // number and commit are baked in last.
            parallel {
                stage('Build game') {
                    steps {
                        sh '''
                            docker build -f game/Dockerfile \
                              --build-arg BUILD_NUMBER="$TAG" \
                              --build-arg GIT_COMMIT="$GIT_COMMIT" \
                              -t "$GAME_IMAGE" .
                        '''
                    }
                }
                stage('Build minotaur') {
                    steps {
                        sh '''
                            docker build -f minotaur/Dockerfile \
                              --build-arg BUILD_NUMBER="$TAG" \
                              --build-arg GIT_COMMIT="$GIT_COMMIT" \
                              -t "$MINOTAUR_IMAGE" .
                        '''
                    }
                }
                stage('Build frontend') {
                    steps {
                        sh 'docker build -f frontend/Dockerfile --build-arg BUILD_NUMBER="$TAG" -t "$FRONTEND_IMAGE" .'
                    }
                }
                stage('Build simbots') {
                    steps {
                        sh 'docker build -f simbots/Dockerfile -t "$SIMBOTS_IMAGE" .'
                    }
                }
            }
        }

        // SRS §6.2 step 6: the images just built, wired together exactly as on
        // the cluster (bots -> frontend nginx -> game -> minotaur), and one bot
        // of each style plays a whole game. Every game must reach `end` and
        // close normally, or nothing is pushed.
        stage('Integration test') {
            environment {
                IMAGE_PREFIX     = "${DOCKERHUB_NAMESPACE}"
                FRONTEND_PUBLISH = '127.0.0.1:'   // a random local port: never clashes
            }
            steps {
                sh '''
                    docker compose -p "$CI_PROJECT" up -d --no-build --wait --wait-timeout 120
                    docker compose -p "$CI_PROJECT" --profile bots run --rm --no-deps simbots \
                      --url ws://frontend:8080/ws --games-per-style 1 --concurrency 4 \
                      --timeout 120 --require-complete
                    # No fallbacks expected with a healthy minotaur service.
                    docker compose -p "$CI_PROJECT" logs --no-log-prefix game \
                      | grep -c '"event":"fallback"' || true
                '''
            }
            post {
                failure {
                    sh 'docker compose -p "$CI_PROJECT" logs --tail 60 || true'
                }
                always {
                    sh 'docker compose -p "$CI_PROJECT" --profile bots down --volumes --remove-orphans || true'
                }
            }
        }

        stage('Push') {
            steps {
                withCredentials([usernamePassword(credentialsId: env.DOCKERHUB_CREDENTIALS_ID,
                                                  usernameVariable: 'DOCKERHUB_USER',
                                                  passwordVariable: 'DOCKERHUB_TOKEN')]) {
                    // A throwaway Docker client config: the login never touches
                    // the jenkins user's ~/.docker and is deleted even on failure.
                    sh '''
                        set -eu
                        DOCKER_CONFIG=$(mktemp -d)
                        export DOCKER_CONFIG
                        trap 'rm -rf "$DOCKER_CONFIG"' EXIT
                        printf '%s' "$DOCKERHUB_TOKEN" | docker login --username "$DOCKERHUB_USER" --password-stdin
                        docker push "$GAME_IMAGE"
                        docker push "$MINOTAUR_IMAGE"
                        docker push "$FRONTEND_IMAGE"
                        docker logout
                    '''
                }
            }
        }

        stage('Deploy') {
            steps {
                // ansible/roles/deploy: refreshes the Jenkins kubeconfig (Phase 0
                // helper), applies k8s/ with every image pinned to this build,
                // waits for every rollout and checks the running images.
                sh '''
                    ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml \
                      -e build_number="$TAG" \
                      -e dockerhub_namespace="$DOCKERHUB_NAMESPACE"
                '''
            }
        }

        stage('Smoke test') {
            steps {
                // Through the Ingress, as a player would load it (SRS §6.2 step 12):
                // the page must show this build's number, and the game server
                // behind /api/ must be this build too (SRS Appendix E). Retries
                // cover the few seconds the Ingress takes to switch to new pods.
                sh '''
                    set +x  # do not trace the page body on every attempt
                    expected="<code id=\\"build\\">$TAG</code>"
                    for attempt in $(seq 1 30); do
                        page=$(curl -fsS --max-time 5 "$APP_URL" 2>/dev/null || true)
                        info=$(curl -fsS --max-time 5 "${APP_URL}api/info" 2>/dev/null || true)
                        if printf '%s' "$page" | grep -qF "$expected" \
                           && printf '%s' "$info" | grep -qF "\\"build\\":\\"$TAG\\""; then
                            echo "Smoke test passed on attempt $attempt: page and game server run build $TAG"
                            echo "$info"
                            exit 0
                        fi
                        sleep 2
                    done
                    echo "Smoke test FAILED: $APP_URL does not run build $TAG after 60 s"
                    printf '%s\n' "$page" | grep -E 'id="build"' || echo "(no build label in the page)"
                    echo "api/info: ${info:-(no answer)}"
                    exit 1
                '''
            }
        }

        // One app_deployed event per deployed image (SRS Appendix B, §8.1 step 1),
        // posted to Logstash's localhost-only HTTP input. The deploy has already
        // succeeded, so if ELK is down this marks the build UNSTABLE instead of
        // failing it.
        stage('Record deployment') {
            steps {
                catchError(buildResult: 'UNSTABLE', stageResult: 'UNSTABLE') {
                    sh '''
                        set -eu
                        model=$(curl -fsS --max-time 5 "${APP_URL}api/info" \
                          | sed -n 's/.*"model_version":"\\([^"]*\\)".*/\\1/p')
                        model=${model:-unknown}
                        for image in "$GAME_IMAGE" "$MINOTAUR_IMAGE" "$FRONTEND_IMAGE"; do
                            ts=$(date -u +%Y-%m-%dT%H:%M:%S.%3NZ)
                            body=$(printf '{"ts":"%s","event":"app_deployed","service":"pipeline","build":"%s","model_version":"%s","image":"%s","commit":"%s"}' \
                              "$ts" "$TAG" "$model" "$image" "$GIT_COMMIT")
                            curl -fsS --max-time 5 -H 'Content-Type: application/json' \
                              --data-binary "$body" "$LOGSTASH_HTTP_URL" >/dev/null
                            echo "app_deployed: $image"
                        done
                    '''
                }
            }
        }
    }

    post {
        failure {
            // Enough cluster state to diagnose a failed deploy from the build log.
            sh '''
                kubectl -n minotaur get deployments,pods -o wide || true
                kubectl -n minotaur get events --sort-by=.lastTimestamp | tail -20 || true
            '''
        }
        cleanup {
            // The images are on Docker Hub now; drop the local tags so they do not
            // pile up. The build cache keeps the layers for the next build.
            sh '''
                docker compose -p "$CI_PROJECT" --profile bots down --volumes --remove-orphans >/dev/null 2>&1 || true
                docker image rm "$GAME_IMAGE" "$MINOTAUR_IMAGE" "$FRONTEND_IMAGE" "$SIMBOTS_IMAGE" >/dev/null 2>&1 || true
            '''
        }
    }
}
