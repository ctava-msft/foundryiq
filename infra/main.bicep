targetScope = 'subscription'

// =====================================================================
// Foundry IQ — Agentic Retrieval for Prior Authorization (lean infra)
//
// Provisions only what the PA showcase needs:
//   - Azure AI Foundry account + project + chat/embedding model deployments
//   - Bing grounding (KS2 for the Foundry IQ knowledge base)
//   - Azure AI Search (KS1) with semantic search + knowledge-agent ready
//   - Storage account (raw policy PDFs + auth requests)
//   - User-assigned managed identity for the workload, plus RBAC
//
// Everything else (AKS, APIM, Cosmos, Defender, Purview, Fabric) was
// removed per docs/SPEC.md §2 (out of scope).
// =====================================================================

@minLength(1)
@maxLength(64)
@description('Name of the environment which is used to generate a short unique hash used in all resources.')
param environmentName string

@minLength(1)
@description('Primary location for all resources')
@allowed([
  'australiaeast'
  'eastus'
  'eastus2'
  'northeurope'
  'southcentralus'
  'swedencentral'
  'uksouth'
  'westus2'
  'westus3'
])
@metadata({
  azd: {
    type: 'location'
  }
})
param location string

@description('Optional override for the resource group name')
param resourceGroupName string = ''

@description('Principal id of the user / service principal running azd. Receives data-plane roles on Search and Foundry for local development.')
param developerPrincipalId string = ''

// =========================================
// Foundry model configuration
// =========================================
param foundryModelDeploymentName string = 'gpt-4.1-mini'
param foundryModelName string = 'gpt-4.1-mini'
param foundryModelVersion string = '2025-04-14'
param foundryModelCapacity int = 30

param fineTuneModelDeploymentName string = 'gpt-4-1-mini-ft'
param fineTuneModelName string = 'gpt-4.1-mini'
param fineTuneModelVersion string = '2025-04-14'
param fineTuneModelCapacity int = 10

param embeddingModelDeploymentName string = 'text-embedding-3-large'
param embeddingModelName string = 'text-embedding-3-large'
param embeddingModelVersion string = '1'
param embeddingModelCapacity int = 30

// =========================================
// Azure AI Search configuration
// =========================================
@allowed(['basic', 'standard', 'standard2', 'standard3'])
param searchSku string = 'basic'
param searchReplicaCount int = 1
param searchPartitionCount int = 1
@description('Default index name created by scripts/create.py')
param searchIndexName string = 'pa-policies'

// =========================================
// Naming
// =========================================
var abbrs = loadJsonContent('./abbreviations.json')
var resourceToken = toLower(uniqueString(subscription().id, environmentName, location))
var tags = { 'azd-env-name': environmentName }

resource rg 'Microsoft.Resources/resourceGroups@2021-04-01' = {
  name: !empty(resourceGroupName) ? resourceGroupName : '${abbrs.resourcesResourceGroups}${environmentName}'
  location: location
  tags: tags
}

// =========================================
// Workload identity (used by scripts + future hosts)
// =========================================
module workloadIdentity './core/identity/userAssignedIdentity.bicep' = {
  name: 'workloadIdentity'
  scope: rg
  params: {
    location: location
    tags: tags
    identityName: '${abbrs.managedIdentityUserAssignedIdentities}foundryiq-${resourceToken}'
  }
}

// =========================================
// Storage account for raw inputs (PDFs, auth requests)
// =========================================
module storage './core/storage/storage-account.bicep' = {
  name: 'storage'
  scope: rg
  params: {
    name: '${abbrs.storageStorageAccounts}${resourceToken}'
    location: location
    tags: tags
    publicNetworkAccess: 'Enabled'
    allowSharedKeyAccess: false
    containers: [
      { name: 'policies' }
      { name: 'auth-requests' }
    ]
  }
}

// =========================================
// Azure AI Search (KS1 backing service)
// =========================================
module searchService './core/search/search-service.bicep' = {
  name: 'searchService'
  scope: rg
  params: {
    name: '${abbrs.searchSearchServices}${resourceToken}'
    location: location
    tags: tags
    sku: searchSku
    replicaCount: searchReplicaCount
    partitionCount: searchPartitionCount
    semanticSearch: 'standard'
    publicNetworkAccess: 'enabled'
    disableLocalAuth: true
  }
}

// =========================================
// Azure AI Foundry (account + project + Bing connection + Search connection)
// =========================================
var foundryName = '${abbrs.cognitiveServicesAccounts}foundryiq-${resourceToken}'
var bingName = 'bing-foundryiq-${resourceToken}'

module foundry './core/ai/foundry.bicep' = {
  name: 'foundry'
  scope: rg
  params: {
    foundryName: foundryName
    bingName: bingName
    location: location
    modelDeploymentName: foundryModelDeploymentName
    modelName: foundryModelName
    modelVersion: foundryModelVersion
    modelCapacity: foundryModelCapacity
    fineTuneModelDeploymentName: fineTuneModelDeploymentName
    fineTuneModelName: fineTuneModelName
    fineTuneModelVersion: fineTuneModelVersion
    fineTuneModelCapacity: fineTuneModelCapacity
    embeddingModelDeploymentName: embeddingModelDeploymentName
    embeddingModelName: embeddingModelName
    embeddingModelVersion: embeddingModelVersion
    embeddingModelCapacity: embeddingModelCapacity
    tags: tags
    enablePrivateEndpoint: false
    publicNetworkAccess: 'Enabled'
    searchServiceResourceId: searchService.outputs.id
    searchServiceEndpoint: searchService.outputs.endpoint
    searchConnectionName: 'aisearch'
  }
}

// =========================================
// RBAC
// =========================================
var roles = {
  // Foundry / Azure OpenAI
  CognitiveServicesOpenAIUser: '5e0bd9bd-7b93-4f28-af87-19fc36ad61bd'
  CognitiveServicesUser: 'a97b65f3-24c7-4388-baec-2e87135dc908'
  AzureAIDeveloper: '64702f94-c441-49e6-a78b-ef80e0188fee'
  // Azure AI Search
  SearchIndexDataContributor: '8ebe5a00-799e-43f5-93ac-243d3dce84a7'
  SearchServiceContributor: '7ca78c08-252a-4471-8644-bb5ff32d4ba0'
  // Storage
  StorageBlobDataContributor: 'ba92f5b4-2d11-453d-a403-e96b0029c9fe'
}

// Helper module that does a role assignment on the resource group
module workloadRoles './core/identity/rg-role-assignment.bicep' = [for (entry, idx) in items(roles): {
  name: 'workload-${entry.key}'
  scope: rg
  params: {
    principalId: workloadIdentity.outputs.identityPrincipalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: entry.value
    nameSeed: 'workload-${entry.key}'
  }
}]

module developerRoles './core/identity/rg-role-assignment.bicep' = [for (entry, idx) in items(roles): if (!empty(developerPrincipalId)) {
  name: 'dev-${entry.key}'
  scope: rg
  params: {
    principalId: developerPrincipalId
    principalType: 'User'
    roleDefinitionId: entry.value
    nameSeed: 'dev-${entry.key}'
  }
}]

// Azure AI Search's system-assigned MI needs read access to the Foundry chat
// deployment so the knowledge agent can call /openai/deployments/.../chat/completions
// during agentic retrieval (query decomposition).
var searchToFoundryRoles = {
  CognitiveServicesOpenAIUser: roles.CognitiveServicesOpenAIUser
  CognitiveServicesUser: roles.CognitiveServicesUser
}
module searchToFoundryRoleAssignments './core/identity/rg-role-assignment.bicep' = [for (entry, idx) in items(searchToFoundryRoles): {
  name: 'search-${entry.key}'
  scope: rg
  params: {
    principalId: searchService.outputs.principalId
    principalType: 'ServicePrincipal'
    roleDefinitionId: entry.value
    nameSeed: 'search-${entry.key}'
  }
}]

// =========================================
// Outputs (consumed by scripts/ and azd .env)
// =========================================
output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_SUBSCRIPTION_ID string = subscription().subscriptionId
output AZURE_RESOURCE_GROUP_NAME string = rg.name

// Foundry
output FOUNDRY_ACCOUNT_NAME string = foundry.outputs.foundryAccountName
output FOUNDRY_ENDPOINT string = foundry.outputs.foundryEndpoint
output FOUNDRY_PROJECT_ENDPOINT string = foundry.outputs.projectEndpoint
output FOUNDRY_PROJECT_NAME string = foundry.outputs.projectName
output FOUNDRY_MODEL_DEPLOYMENT_NAME string = foundryModelDeploymentName
output EMBEDDING_MODEL_DEPLOYMENT_NAME string = embeddingModelDeploymentName
output AZURE_OPENAI_ENDPOINT string = foundry.outputs.foundryEndpoint

// Bing
output BING_CONNECTION_NAME string = foundry.outputs.bingConnectionName
output BING_RESOURCE_ID string = foundry.outputs.bingResourceId

// AI Search
output AZURE_SEARCH_ENDPOINT string = searchService.outputs.endpoint
output AZURE_SEARCH_SERVICE_NAME string = searchService.outputs.name
output AZURE_SEARCH_INDEX_NAME string = searchIndexName
output AZURE_SEARCH_CONNECTION_NAME string = foundry.outputs.searchConnectionName

// Storage
output AZURE_STORAGE_ACCOUNT string = storage.outputs.name
output AZURE_STORAGE_BLOB_ENDPOINT string = storage.outputs.primaryEndpoints.blob

// Workload identity
output AZURE_CLIENT_ID string = workloadIdentity.outputs.identityClientId
output WORKLOAD_IDENTITY_PRINCIPAL_ID string = workloadIdentity.outputs.identityPrincipalId
