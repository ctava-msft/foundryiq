@description('Principal id (user or service principal) receiving the role')
param principalId string

@allowed(['User', 'ServicePrincipal', 'Group'])
param principalType string = 'ServicePrincipal'

@description('Role definition GUID (not full id)')
param roleDefinitionId string

@description('Seed used to derive a deterministic role assignment name')
param nameSeed string

resource ra 'Microsoft.Authorization/roleAssignments@2022-04-01' = {
  name: guid(resourceGroup().id, principalId, roleDefinitionId, nameSeed)
  properties: {
    principalId: principalId
    principalType: principalType
    roleDefinitionId: subscriptionResourceId('Microsoft.Authorization/roleDefinitions', roleDefinitionId)
  }
}
