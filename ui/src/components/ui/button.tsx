import type { ComponentProps } from 'react'
import { cva, type VariantProps } from 'class-variance-authority'
import { Slot } from 'radix-ui'
import { cn } from '../../lib/utils.ts'

// One filled primary per screen; everything else is secondary (outlined) or a quiet link.
// Press feedback: 97% for buttons, 95% for icon buttons, none for text links.
const buttonVariants = cva(
  'inline-flex shrink-0 items-center justify-center gap-2 whitespace-nowrap rounded-md text-sm font-medium transition-[color,background-color,box-shadow,scale] duration-150 active:scale-[.97] active:duration-[90ms] disabled:pointer-events-none disabled:opacity-60 [&_svg]:size-4 [&_svg]:shrink-0',
  {
    variants: {
      variant: {
        primary: 'bg-primary text-primary-foreground hover:bg-primary/85',
        secondary: 'border border-border bg-card shadow-card hover:bg-accent hover:border-input',
        ghost: 'text-muted-foreground hover:bg-accent hover:text-foreground',
        link: 'underline underline-offset-4 decoration-input hover:decoration-current',
      },
      size: {
        default: 'h-9 px-3',
        sm: 'h-8 px-2.5 text-xs',
        icon: 'size-9 active:scale-95',
      },
    },
    compoundVariants: [{ variant: 'link', className: 'h-auto px-0 active:scale-100' }],
    defaultVariants: { variant: 'secondary', size: 'default' },
  },
)

export function Button({ className, variant, size, asChild = false, ...props }: ComponentProps<'button'> & VariantProps<typeof buttonVariants> & { asChild?: boolean }) {
  const Component = asChild ? Slot.Root : 'button'
  return <Component className={cn(buttonVariants({ variant, size }), className)} {...props} />
}
