// Minotaur Maze app pipeline (SRS §6.2), Phase 1 walking skeleton.
//
//   push to main -> checkout -> gitleaks | tests + lint (in parallel)
//     -> build game and minotaur images tagged <build>
//     -> push to Docker Hub -> Ansible deploy -> rollout -> Ingress smoke test
//
// Any failure before "Push" means nothing reaches Docker Hub or the cluster.
// Images are tagged with the Jenkins build number only, never `latest`, so
// every deploy changes the pod template and Kubernetes rolls out.
//
// Later phases add: level validation, the fun check, the bot integration test,
// Trivy (report only) and notifications (SRS §6.2 steps 5-7, 9, 13).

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
        timeout(time: 15, unit: 'MINUTES')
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

        // The Ingress, reached through the minotaur-ingress-forward systemd unit.
        APP_URL = 'http://localhost:8081/'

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

        // gitleaks and the two test suites are independent; run them together
        // and stop all three as soon as one fails.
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
                // The Dockerfiles' `test` stage runs pytest and ruff against the
                // same dependencies the image ships with. type=cacheonly keeps
                // the result in the build cache without leaving an image behind.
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
            }
        }

        stage('Build images') {
            // Reuses the dependency layers cached by the test builds; the build
            // number and commit are baked in last (game shows them on its page).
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
                        docker logout
                    '''
                }
            }
        }

        stage('Deploy') {
            steps {
                // ansible/roles/deploy: refreshes the Jenkins kubeconfig (Phase 0
                // helper), applies k8s/ with both images pinned to this build,
                // waits for both rollouts and checks the running images.
                sh '''
                    ansible-playbook -i ansible/inventory/hosts.yml ansible/deploy.yml \
                      -e build_number="$TAG" \
                      -e dockerhub_namespace="$DOCKERHUB_NAMESPACE"
                '''
            }
        }

        stage('Smoke test') {
            steps {
                // Through the Ingress, as a player would load it. The page must
                // show this build's number (SRS §6.2 step 12). Retries cover the
                // few seconds the Ingress takes to switch to the new pod.
                sh '''
                    set +x  # do not trace the page body on every attempt
                    expected="<code id=\\"build\\">$TAG</code>"
                    for attempt in $(seq 1 30); do
                        page=$(curl -fsS --max-time 5 "$APP_URL" 2>/dev/null || true)
                        if printf '%s' "$page" | grep -qF "$expected"; then
                            echo "Smoke test passed on attempt $attempt: $APP_URL shows build $TAG"
                            exit 0
                        fi
                        sleep 2
                    done
                    echo "Smoke test FAILED: $APP_URL does not show build $TAG after 60 s"
                    printf '%s\n' "$page" | grep -E 'id="(build|commit)"' || echo "(no build label in the response)"
                    exit 1
                '''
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
            sh 'docker image rm "$GAME_IMAGE" "$MINOTAUR_IMAGE" >/dev/null 2>&1 || true'
        }
    }
}
