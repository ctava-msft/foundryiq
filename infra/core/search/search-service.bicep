@description('Name of the Azure AI Search service')
param name string

@description('Location for the service')
param location string = resourceGroup().location

@description('Tags')
param tags object = {}

@allowed(['free', 'basic', 'standard', 'standard2', 'standard3'])
param sku string = 'basic'

@minValue(1)
@maxValue(12)
param replicaCount int = 1

@allowed([1, 2, 3, 4, 6, 12])
param partitionCount int = 1

@allowed(['disabled', 'free', 'standard'])
param semanticSearch string = 'standard'

@allowed(['enabled', 'disabled'])
param publicNetworkAccess string = 'enabled'

@description('Disable admin / API key authentication (force Entra ID)')
param disableLocalAuth bool = true

resource search 'Microsoft.Search/searchServices@2024-03-01-preview' = {
  name: name
  location: location
  tags: tags
  sku: {
    name: sku
  }
  identity: {
    type: 'SystemAssigned'
  }
  properties: {
    replicaCount: replicaCount
    partitionCount: partitionCount
    hostingMode: 'default'
    semanticSearch: semanticSearch
    publicNetworkAccess: publicNetworkAccess
    disableLocalAuth: disableLocalAuth
  }
}

output id string = search.id
output name string = search.name
output endpoint string = 'https://${search.name}.search.windows.net'
output principalId string = search.identity.principalId
