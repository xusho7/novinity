param name string
param location string

// Upload the built frontend in a later release workflow. Do not connect a
// repository or request a deployment token during infrastructure provisioning.
resource site 'Microsoft.Web/staticSites@2023-12-01' = {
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

output origin string = 'https://${site.properties.defaultHostname}'
