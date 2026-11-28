targetScope = 'resourceGroup'

param backendLocation string = 'japaneast'
@description('Select a supported Static Web Apps region during bootstrap.')
param frontendLocation string = 'eastasia'
param registryName string = 'acrnovinity'
param environmentName string = 'novinity-workload-env'
param backendName string = 'novinity-backend'
param frontendName string = 'novinity-frontend'
param reuseExistingFrontend bool = false
@description('Existing user-assigned managed identity with registry pull permission.')
param pullIdentityName string

@description('ACR manifest digest of an already built Linux AMD64 backend image.')
@minLength(71)
@maxLength(71)
param imageDigest string

@description('Existing Supabase Auth HTTPS project origin.')
param supabaseUrl string
@allowed(['ES256', 'RS256'])
param supabaseJwtAlgorithm string
@description('IPv4-capable Supavisor Session pooler hostname from the Supabase Connect panel.')
param databaseHost string
@description('Session pooler username for the restricted Novinity database role.')
param databaseUser string
param databaseName string = 'postgres'
@secure()
@minLength(1)
param databasePassword string

resource registry 'Microsoft.ContainerRegistry/registries@2023-07-01' existing = {
  name: registryName
}

resource pullIdentity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: pullIdentityName
}

// Use a dedicated name. Before applying, check that any existing environment
// with this name is Workload Profiles and matches this Consumption configuration.
resource environment 'Microsoft.App/managedEnvironments@2026-01-01' = {
  name: environmentName
  location: backendLocation
  properties: {
    appLogsConfiguration: {
      // Azure CLI serializes --logs-destination none as null.
      destination: null
    }
    workloadProfiles: [
      {
        name: 'Consumption'
        workloadProfileType: 'Consumption'
      }
    ]
  }
}

module frontend 'modules/static-web-app.bicep' = {
  name: 'novinity-frontend-infrastructure'
  params: {
    name: frontendName
    location: frontendLocation
    reuseExisting: reuseExistingFrontend
  }
}

module backend 'modules/container-app.bicep' = {
  name: 'novinity-backend-infrastructure'
  params: {
    name: backendName
    location: backendLocation
    environmentId: environment.id
    pullIdentityId: pullIdentity.id
    registryServer: registry.properties.loginServer
    imageDigest: imageDigest
    frontendOrigin: frontend.outputs.origin
    supabaseUrl: supabaseUrl
    supabaseJwtAlgorithm: supabaseJwtAlgorithm
    databaseHost: databaseHost
    databaseUser: databaseUser
    databaseName: databaseName
    databasePassword: databasePassword
  }
}

output frontendOrigin string = frontend.outputs.origin
output backendOrigin string = backend.outputs.origin
