param name string
param location string
param environmentId string
param pullIdentityId string
param registryServer string
param imageDigest string
param frontendOrigin string
param supabaseUrl string
param supabaseJwtAlgorithm string
param databaseHost string
param databaseUser string
param databaseName string
@secure()
param databasePassword string

var port = 8000
var healthRequest = {
  path: '/hello'
  port: port
  scheme: 'HTTP'
}
var publicSettings = {
  NOVINITY_CORS_ORIGINS: frontendOrigin
  SUPABASE_URL: supabaseUrl
  SUPABASE_JWT_ALGORITHM: supabaseJwtAlgorithm
  NOVINITY_DB_HOST: databaseHost
  NOVINITY_DB_PORT: '5432'
  NOVINITY_DB_NAME: databaseName
  NOVINITY_DB_USER: databaseUser
  NOVINITY_DB_SSLMODE: 'verify-full'
  NOVINITY_DB_SSLROOTCERT: '/etc/novinity/certs/supabase-ca.pem'
  NOVINITY_JOB_DISCOVERY_LIVE: 'false'
  NOVINITY_JOB_MATCHING_LIVE: 'false'
  NOVINITY_JOB_ROADMAP_LIVE: 'false'
  NOVINITY_JOB_RECOMMENDATIONS_LIVE: 'false'
}

var publicEnvironment = [for setting in items(publicSettings): {
  name: setting.key
  value: setting.value
}]

resource app 'Microsoft.App/containerApps@2026-01-01' = {
  name: name
  location: location
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${pullIdentityId}': {}
    }
  }
  properties: {
    environmentId: environmentId
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: {
        external: true
        allowInsecure: false
        targetPort: port
        transport: 'auto'
      }
      registries: [
        {
          server: registryServer
          identity: pullIdentityId
        }
      ]
      secrets: [
        {
          name: 'database-password'
          value: databasePassword
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'backend'
          image: '${registryServer}/novinity-backend@${imageDigest}'
          // Inherit the Dockerfile's port 8000 and single Uvicorn worker.
          env: concat(
            publicEnvironment,
            [{ name: 'NOVINITY_DB_PASSWORD', secretRef: 'database-password' }]
          )
          resources: {
            cpu: 2
            memory: '4Gi'
          }
          probes: [
            {
              type: 'Startup'
              httpGet: healthRequest
              periodSeconds: 5
              timeoutSeconds: 2
              failureThreshold: 30
            }
            {
              type: 'Readiness'
              httpGet: healthRequest
              periodSeconds: 5
              timeoutSeconds: 2
              failureThreshold: 3
            }
            {
              type: 'Liveness'
              httpGet: healthRequest
              periodSeconds: 10
              timeoutSeconds: 2
              failureThreshold: 3
            }
          ]
        }
      ]
      scale: {
        minReplicas: 0
        maxReplicas: 1
      }
    }
  }
}

output origin string = 'https://${app.properties.configuration.ingress.fqdn}'
