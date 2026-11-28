param name string
param location string
param reuseExisting bool

// Upload the built frontend in a later release workflow. Do not connect a
// repository or request a deployment token during infrastructure provisioning.
resource site 'Microsoft.Web/staticSites@2023-12-01' = if (!reuseExisting) {
  name: name
  location: location
  sku: {
    name: 'Free'
    tier: 'Free'
  }
  properties: {
    stagingEnvironmentPolicy: 'Disabled'
  }
}

resource existingSite 'Microsoft.Web/staticSites@2023-12-01' existing = {
  name: name
}

var hostname = reuseExisting ? existingSite.properties.defaultHostname : site!.properties.defaultHostname
output origin string = 'https://${hostname}'
