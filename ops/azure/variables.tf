variable "subscription_id" {
  description = "Shown by: az account show --query id"
  type        = string
}

variable "location" {
  description = "Student subscriptions only allow some regions. If this one is refused, try another."
  type        = string
  default     = "germanywestcentral"
}

variable "image" {
  description = "Container image of the first deployment, for example ghcr.io/you/aerotrace:latest"
  type        = string
}

variable "github_repository" {
  description = "owner/name, exactly as on GitHub"
  type        = string
  validation {
    condition     = can(regex("^[^/ ]+/[^/ ]+$", var.github_repository))
    error_message = "Write it as owner/name."
  }
}

variable "github_ids" {
  description = "Permanent numbers of the owner and of the repository. Null for a repository from before 15 July 2026"
  type        = object({ owner = string, repository = string })
  default     = null
}

variable "alert_email" {
  type = string
}

variable "monthly_budget" {
  description = "In the currency of the subscription"
  type        = number
  default     = 5
}

variable "budget_start" {
  description = "First day of the current month"
  type        = string
  default     = "2027-01-01T00:00:00Z"
}

variable "llm_key" {
  description = "API key of the language model. Set it with TF_VAR_llm_key, not in a file. Empty: search only"
  type        = string
  default     = ""
  sensitive   = true
}

variable "models" {
  description = "Models in order of preference, all used with llm_key. effort: how long a reasoning model thinks"
  type        = list(object({ url = string, model = string, effort = string }))
  default = [
    { url = "https://api.groq.com/openai/v1", model = "qwen/qwen3.8-27b", effort = "none" },
    { url = "https://api.groq.com/openai/v1", model = "openai/gpt-oss-120b", effort = "low" },
  ]
  validation {
    condition     = length(var.models) >= 1 && length(var.models) <= 3
    error_message = "Give one to three models."
  }
}

variable "llm_calls_per_day" {
  description = "Stay under the free limit of the provider, all models together"
  type        = number
  default     = 180
}

variable "llm_calls_per_visitor" {
  description = "A question is 1 to 4 calls, an agent task counts for 9"
  type        = number
  default     = 30
}
