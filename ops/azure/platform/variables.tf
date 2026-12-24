variable "subscription_id" { type = string }
variable "tenant_id" { type = string }

variable "administrator_id" {
  description = "Object id of the person who may give orders to the cluster"
  type        = string
}

variable "owner_email" {
  description = "Gets the budget alerts and the first account of the website"
  type        = string
}

variable "location" {
  description = "Region of the cluster, with processors for this account"
  type        = string
  default     = "denmarkeast"
}

variable "database_location" {
  description = "Can differ from location: Azure refuses new databases to student accounts in some regions"
  type        = string
}

variable "machine" {
  description = "2 processors and 8 GB"
  type        = string
  default     = "Standard_B2as_v2"
}

variable "budget" {
  description = "Monthly, in the currency of the subscription. Azure sends e-mails; it does not stop anything"
  type        = number
  default     = 20
}

variable "budget_start" {
  type    = string
  default = "2027-01-01T00:00:00Z"
}
