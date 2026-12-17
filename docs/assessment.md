## Eight Assessment Questions – DataStraw Smart Roster Management System

### 1. How did you model employees, brands, processes, pods, and their relationships?

I used a relational database model with separate entities for employees, brands, processes, operational pods, assignments, and scheduling requirements. Foreign keys and database constraints maintain relationships and data integrity. Employees can belong to pods and be assigned to multiple brands or processes, while pod leads are associated with the pods they supervise. This supports both dedicated single-resource brands and brands with multiple employees handling different or overlapping processes.

### 2. How does your system generate a roster and determine whether it satisfies the required constraints?

The system uses Google OR-Tools CP-SAT to generate monthly rosters. It considers employee eligibility, availability, approved leaves, weekly offs, shift overlaps, process requirements, and staffing capacity. Mandatory requirements are modelled as hard constraints, while preferences and workload balancing are handled through a soft optimization objective. A separate validation service checks the generated roster and records hard violations and warnings before publication.

### 3. How did you handle the difference between single-resource brands and brands with multiple employees?

The scheduling engine uses employee-to-brand and employee-to-process assignments rather than assuming that every brand has the same staffing structure. For single-resource brands, the assigned employee must cover all applicable processes and operating days. For multiple-resource brands, eligible employees can cover separate or overlapping processes, with minimum staffing requirements enforced independently for each process.

### 4. What happens when an employee manages all processes for a brand but is unavailable on a required working day?

The system evaluates the employee's availability against the brand's and processes' operating requirements. If the employee is unavailable and no eligible backup can maintain the required coverage, the validator identifies a hard coverage conflict. The system records the impact and can recommend eligible backup resources. Applying a backup or regenerating the affected schedule creates a new review-required draft instead of silently modifying the published roster.

### 5. How does your system handle conflicting requirements or insufficient staffing?

The CP-SAT scheduling model distinguishes mandatory constraints from preferences. Mandatory requirements such as employee eligibility, availability, leave, staffing, and shift compatibility cannot be silently overridden. The validation service identifies unresolved hard violations and soft warnings, records affected dates and processes, and provides coverage diagnostics. When a valid schedule cannot be generated, the operations manager must review the reported conflicts and decide on corrective action.

### 6. Which parts of the process did you automate, and which did you leave under human control? Why?

I automated roster generation, constraint validation, coverage analysis, conflict detection, backup recommendations, impact tracking, notifications, and exports. Human control is retained for leave decisions, manual roster changes, Pod Lead approvals, and final publication. This approach reduces repetitive scheduling work while ensuring that operational decisions and final roster approval remain accountable to authorized personnel.

### 7. If the company doubled its team and brand count, what would you change about your solution?

I would evaluate the scheduling engine's performance with larger datasets and introduce more scalable PostgreSQL indexing and query optimization. I would also consider background job processing for computationally intensive roster generation, caching frequently accessed scheduling data, and stronger monitoring. The existing separation between the API, persistence layer, and scheduling services would allow these improvements without requiring a complete architectural redesign.

### 8. If you had one additional week to work on this, what would you improve first?

I would prioritize production reliability and operational readiness. This would include end-to-end testing with larger and more complex staffing scenarios, PostgreSQL backup and restoration drills, performance testing of the CP-SAT scheduling engine, and improved monitoring. I would also refine conflict explanations and backup recommendations so operations managers can understand and resolve coverage issues more efficiently.
